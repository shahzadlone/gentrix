"""Public event cursors, scope and negotiation across independent peers."""
import fcntl
import json
import os
import select
import shlex
import shutil
import signal
import socket
import subprocess as sp
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

from runtime import BIN, LocalDesk, OP, stop, until


class Events(LocalDesk):
    gents_reads = {'gents.adapter': 'adapter', 'gents.runtime': 'runtime', 'gents.read': 'list', 'gents.inbox': 'inbox'}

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

    def test_restart_impact_keeps_a_drained_terminal_until_its_leader_exits(self):
        os.mkfifo(self.root / 'release')
        fd = os.open(self.root / 'release', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, fd)
        pane = self.cli('open', '--purpose', 'private-title', '--', '/usr/bin/python3', '-c', '''
import os, select, signal
signal.signal(signal.SIGHUP, signal.SIG_IGN)
gate = os.open('release', os.O_RDONLY)
os.write(1, b'private-output')
os.closerange(0, 3)
if select.select([gate], [], [], 20)[0]:
    os._exit(9)
''')
        cut = self.events()
        program, = cut['snapshot']['programs']
        if not program['eof']:
            page = self.events('--after', cut['resume'], '--wait', '3000')
            program = page['events'][-1]['activity']['program']
        self.assertEqual((program['exit'], program['eof']), (None, True))
        target = program['target']
        owner = target['instance']
        args = ('health', '--impact', '--instance', owner['boot'], owner['keeper'])
        before = self.status(pane)
        raw = self.cli(*args)
        for secret in ('private-', 'release', str(self.root), 'grants', 'pid'):
            self.assertNotIn(secret, raw)
        report = json.loads(raw)
        self.assertEqual(report['instance'], owner)
        self.assertEqual(report['sequence'], self.events()['snapshot']['cursor']['sequence'])
        entry, = report['tasks']
        self.assertEqual((entry['target'], entry['exit'], entry['eof']), (target, None, True))
        self.assertEqual(self.status(pane), before)
        os.write(fd, b'go')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 9)
        self.assertEqual(json.loads(self.cli(*args))['tasks'], [])

    def test_controls_pin_one_terminal_and_observe_distinct_owners_without_requesting_grants(self):
        pane = self.cli('open', '--', '/bin/cat')
        peer = self.cli('open', '--', '/bin/cat')
        address = json.loads(self.cli('address', pane))
        target = address['target']
        self.cli('controls', peer, '--target', json.dumps(target), failure='Stale')
        self.cli('controls', pane, '--target', json.dumps(dict(target, occupant='2')), failure='Stale')
        for right, method in [('write', 'terminal.input'), ('size', 'terminal.resize')]:
            rpc = self.connect(['view.attach', method])
            view = rpc(attach=dict(target=target))['attached']['view']
            self.assertEqual(rpc(grant=dict(view=view, right=right, expected='0'))['granted']['owner'], view)
        before = self.cli('list'), self.cli('journal')
        sample = json.loads(self.cli('controls', 'task:' + address['task'], '--target', json.dumps(target)))
        self.assertEqual(sample, dict(target=target, size=dict(cols=80, rows=24), grants=self.status(pane)['grants'],
                                      eof=False, paste=dict(pending=False, interrupted=None),
                                      modes=dict(applicationCursor=False, bracketedPaste=False, alternate=False, kittyFlags=0)))
        rpc = self.connect(['terminal.controls'])
        self.assertEqual(rpc(controls=dict(target=target)), {'controls': sample})
        self.assertEqual(rpc(controls=dict(target=dict(target, occupant='2'))), {'refused': 'stale'})
        with self.assertRaises(EOFError):
            rpc(attach=dict(target=target))
        with self.assertRaises(EOFError):
            self.connect(['terminal.controls'])(capture=dict(target=target))
        with self.assertRaises(EOFError):
            self.connect(['terminal.paste', 'program.wait'])(controls=dict(target=target))
        self.assertNotEqual(sample['grants']['writer']['owner'], sample['grants']['size']['owner'])
        self.assertEqual((self.cli('list'), self.cli('journal')), before)

    def test_negotiated_description_and_authority(self):
        rpc = self.connect(['describe'], ['events.subscribe', 'tab.end', 'run.stop', 'pane.close', 'run.emergency', 'future', 'storage.status'])
        info = rpc(describe={})['description']
        self.assertEqual(info['limits'], dict(control=65536, input=512, outstanding=1))
        self.assertEqual([m['capability'] for m in info['methods']],
                         ['describe', 'events.subscribe', 'storage.status'])
        self.assertEqual(rpc(keeper_witness={}), {'refused': 'denied'})
        with self.assertRaises(EOFError):
            self.connect(['storage.status'])(components={})
        with self.assertRaises(EOFError):
            self.connect(['host.components'])(keeper_capacity={})
        with self.assertRaises(EOFError):
            self.connect(['host.capacity'])(capacity={})
        budget = self.connect(['host.capacity'])(keeper_capacity={})['keeper_capacity']
        self.assertEqual(budget, json.loads(self.cli('health', '--limits')))
        self.assertEqual((budget['spaces']['used'], budget['tabs'], budget['panes']['used']), (1, 0, 0))
        self.assertEqual((budget['operations']['used'], budget['temporaryOperations']['used']), (0, 0))
        services = self.connect(['host.components'])(components={})['components']
        for component in ['node', 'keeper']:
            self.assertEqual(services[component]['protocol'], 1)
            self.assertRegex(services[component]['version'], r'^\d+\.\d+\.\d+$')
        with self.assertRaises(EOFError):
            self.connect(['storage.footprint'])(capacity={})
        with self.assertRaises(EOFError):
            self.connect(['storage.capacity'])(footprint={})
        space = self.connect(['storage.capacity'])
        self.assertIn('capacity', space(capacity={}))
        cli = json.loads(self.cli('describe'))
        self.assertEqual(cli['instance'], info['instance'])
        self.assertIn('tab.end', [m['capability'] for m in cli['methods']])
        self.assertIn('run.stop', [m['capability'] for m in cli['methods']])
        self.assertIn('pane.close', [m['capability'] for m in cli['methods']])
        pane, tab = '2' * 32, '3' * 32
        self.assertEqual(rpc(review_stop=dict(tab=tab, expected='1', pane=pane)), {'refused': 'denied'})
        change = dict(stop=dict(pane=pane, review='4' * 32))
        request = dict(instance=cli['instance'], operation=OP, tab=tab, expected='1', change=change)
        self.assertEqual(rpc(edit=request), {'refused': 'denied'})
        self.assertEqual(rpc(review_close=dict(tab=tab, expected='1', pane=pane)), {'refused': 'denied'})
        close = dict(request, change=dict(close=change['stop']))
        self.assertEqual(rpc(edit=close), {'refused': 'denied'})
        target = dict(instance=info['instance'], pane=pane, run='5' * 32, attempt='6' * 32, occupant='1')
        self.assertEqual(rpc(review_emergency=dict(target=target, tab=None, hold=None)), {'refused': 'denied'})
        self.assertEqual(rpc(emergency_stop=dict(review=OP)), {'refused': 'denied'})
        self.cli('inspect', OP, failure='Missing')
        unscoped = self.connect(['tab.edit', 'tab.end'])
        with self.assertRaises(EOFError):
            unscoped(edit=request)
        (self.root / 'state/gentrix/layouts').chmod(0o750)
        self.cli('open', failure='StorageBlocked')
        methods = {m['capability']: m for m in json.loads(self.cli('describe'))['methods']}
        self.assertTrue(methods['run.open']['blocked'])
        self.assertTrue(methods['operation.receipt']['blocked'])
        self.assertFalse(methods['storage.stage']['blocked'])
        self.assertFalse(methods['storage.capacity']['blocked'])
        self.assertEqual(space(capacity={}), {'refused': 'unknown'})
        self.assertEqual(rpc(storage={}), {'storage': {'fault': 'access'}})
        inspect = self.connect(['storage.status', 'storage.stage'])
        self.assertEqual(inspect(storage={}), {'storage': {'fault': 'access', 'stage': 'request'}})
        self.assertTrue(methods['pane.transfer']['blocked'])
        self.assertTrue(methods['pane.arrange_history']['blocked'])
        self.assertTrue(methods['pane.arrange_group']['blocked'])
        self.assertTrue(methods['shell.directory']['blocked'])
        self.assertTrue(methods['shell.scratch']['blocked'])
        self.assertFalse(methods['run.scratch']['blocked'])
        self.assertTrue(methods['shell.first_slot']['blocked'])
        self.assertTrue(methods['layout.interrupted']['blocked'])
        self.assertTrue(methods['shell.split_directory']['blocked'])
        self.assertTrue(methods['shell.managed']['blocked'])
        self.assertTrue(methods['shell.managed_project']['blocked'])
        self.assertTrue(methods['shell.managed_project_split']['blocked'])
        self.assertTrue(methods['gents.reorder']['blocked'])
        self.assertTrue(methods['gents.origin']['blocked'])
        self.assertTrue(methods['gents.session_links']['blocked'])
        self.assertTrue(methods['files.create']['blocked'])
        self.assertTrue(methods['project.relocate']['blocked'])
        self.assertTrue(methods['project.promote']['blocked'])
        self.assertFalse(methods['gents.queue']['blocked'])
        self.assertFalse(methods['gents.updates']['blocked'])
        self.assertFalse(methods['gents.request_check']['blocked'])
        self.assertFalse(methods['gents.adapter']['blocked'])
        self.assertFalse(methods['gents.runtime']['blocked'])
        self.assertFalse(methods['gents.inbox']['blocked'])
        self.assertFalse(methods['gents.questions']['blocked'])
        self.assertFalse(methods['gents.question']['blocked'])
        self.assertFalse(methods['gents.question_state']['blocked'])
        self.assertFalse(methods['gents.reply']['blocked'])
        self.assertFalse(methods['gents.usage']['blocked'])
        self.assertFalse(methods['gents.tools']['blocked'])
        self.assertTrue(methods['run.stop']['blocked'])
        self.assertTrue(methods['pane.close']['blocked'])
        self.assertFalse(methods['run.emergency']['blocked'])
        self.assertFalse(methods['viewport.release']['blocked'])
        self.assertFalse(methods['run.memory']['blocked'])
        self.assertFalse(methods['run.pressure']['blocked'])
        self.assertEqual(json.loads(self.cli('pressure'))['instance'], info['instance'])
        self.assertEqual(json.loads(self.cli('memory'))['instance'], info['instance'])
        self.assertFalse(methods['events.subscribe']['blocked'])
        self.assertEqual(self.events()['snapshot']['programs'], [])

    def test_live_examples_are_pinned_observations_never_grants_or_action_replays(self):
        desk = json.loads(self.cli('describe', '--examples'))
        self.assertIsNone(desk['scope'])
        self.assertNotIn('pane.history', desk['examples'])
        host = shlex.split(desk['examples']['run.resources']['command'])
        self.assertEqual(host[:3], ['gentrix', 'resources', '--instance'])
        self.assertEqual(json.loads(self.cli(*host[1:]))['tasks'], [])
        pane = self.cli('open', '--purpose', "private ' ; echo unexpected", '--', '/bin/cat')
        other = self.cli('split', pane, 'right', '1', '--', '/bin/cat')
        address = json.loads(self.cli('address', pane))
        target = address['target']
        task = 'task:' + address['task']
        owner = target['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        args = ('describe', '--examples', task, '--target', json.dumps(target), *guard)
        before = self.status(pane)
        layout = json.loads(self.cli('tabs'))['layout']
        journal = self.cli('journal')
        sample = json.loads(self.cli(*args))
        self.assertEqual(sample['description'], json.loads(self.cli('describe', *guard)))
        self.assertEqual(sample['scope'], dict(task=address['task'], target=target, space=address['space'],
                         tab=address['tab'], tabRevision='2', layoutRevision=layout['revision'], active=True, split=True))
        for secret in ('unexpected', str(self.root), 'grants', '"writer"', other):
            self.assertNotIn(secret, json.dumps([sample['scope'], sample['examples']]))
        examples = sample['examples']
        self.assertTrue({'tab.inspect','pane.transfer','program.wait','program.exit','run.processes','task.resolve',
                         'storage.stage','storage.capacity','journal.status','layout.folder','gents.link',
                         'pane.history','pane.retention','events.subscribe','output.wait','program.reports','program.timeline','program.reporter','task.references',
                         'terminal.controls', 'output.bells', 'program.evidence'} <= examples.keys())
        self.assertTrue({'terminal.input','terminal.resize','tab.end','pane.close','run.open','run.stop',
                         'viewport.release','program.report','program.screen_hint'}.isdisjoint(examples))
        for name, example in examples.items():
            program, *command = shlex.split(example['command'])
            self.assertEqual(program, 'gentrix')
            if name in ('layout.folder', 'gents.link'):
                verb = ['recovery-folder', 'show'] if name == 'layout.folder' else ['gents', 'linked']
                self.assertEqual(command[:4], [*verb, task, '--target'])
                self.assertEqual(json.loads(command[4]), target)
                self.assertEqual(tuple(command[5:]), guard)
                self.cli(*command[:-1], '7' * 32, failure='Stale')
                self.assertEqual(json.loads(self.cli(*command, failure='Missing')), {'refused': 'missing'})
                continue
            self.assertIn(command[0], ['describe', 'address', 'health', 'storage', 'journal', 'footprint', 'cache', 'pending', 'projects', 'temporary', 'gents',
                                       'events', 'jobs', 'controls', 'memory', 'pressure', 'reports', 'retention', 'task-references', 'evidence', 'history', 'output-cursor', 'wait',
                                       'park-review', 'move-pane-review', 'arrange-review', 'split-review'])
            if '--target' in command:
                self.assertEqual(json.loads(command[-1]), target)
                self.cli(*command[:-1], json.dumps(dict(target, occupant='2')), failure='Stale')
            else:
                self.assertEqual(tuple(command[-3:]), guard)
                self.cli(*command[:-1], '7'*32, failure='Stale')
            if command[0] == 'gents':
                self.assertEqual(command[1:], [self.gents_reads[name], *guard])
                self.assertEqual(json.loads(self.cli(*command, failure='NotConfigured')), {'refused': 'not_configured'})
                continue
            result = self.cli(*command)
            if name == 'program.evidence':
                self.assertEqual(command[:-1], ['reports', task, '--explain', '--target'])
                self.assertEqual(json.loads(result)['screen']['status'], 'not_requested')
            if command[0] == 'wait':
                self.assertFalse(json.loads(result)['observed'])
                self.assertEqual(json.loads(self.cli('observe', data=json.dumps(example['request']).encode())), json.loads(result))
            if name == 'events.subscribe':
                self.assertTrue(json.loads(result)['resume'].endswith(':' + address['tab']))
        self.assertEqual(self.status(pane), before)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)
        self.assertEqual(self.cli('journal'), journal)
        self.cli('describe', '--examples', task, '--target', json.dumps(dict(target, occupant='2')), failure='Stale')
        self.cli('describe', '--examples', 'task:' + json.loads(self.cli('address', other))['task'],
                 '--target', json.dumps(target), failure='Stale')
        parked = json.loads(self.cli('park', address['tab'], '2', 'unlimited'))['changed']
        held = json.loads(self.cli(*args))
        self.assertFalse(held['scope']['active'])
        self.assertEqual(held['scope']['inactive'], {'parked': parked['hold']['operation']})
        self.assertNotIn('pane.transfer', held['examples'])
        self.cli(*shlex.split(examples['tab.inspect']['command'])[1:], failure='Stale')
        (self.root / 'state/gentrix/layouts').chmod(0o750)
        self.cli('open', failure='StorageBlocked')
        blocked = json.loads(self.cli(*args))
        self.assertNotIn('project.inspect', blocked['examples'])
        self.assertNotIn('journal.status', blocked['examples'])
        storage = shlex.split(blocked['examples']['storage.stage']['command'])
        self.assertEqual(storage, ['gentrix', 'storage', '--explain', *guard])
        self.assertEqual(json.loads(self.cli(*storage[1:])), {'storage': {'fault': 'access', 'stage': 'request'}})
        for name in ('gents.adapter', 'gents.runtime', 'gents.read', 'gents.inbox'):
            self.assertEqual(blocked['examples'][name], desk['examples'][name])
        self.assertNotIn('gents.origin', blocked['examples'])
        self.assertNotIn('gents.session_links', blocked['examples'])
        self.assertTrue({'layout.folder', 'gents.link'}.isdisjoint(blocked['examples']))
        self.assertIn('viewport.cache', blocked['examples'])
        self.assertIn('events.subscribe', blocked['examples'])
        self.assertEqual(self.status(pane)['grants'], before['grants'])

    def test_json_observations_match_live_scopes_without_grants_or_implicit_authority(self):
        pane = self.cli('open', '--operation', OP, '--purpose', 'private-purpose', '--', '/bin/cat')
        self.cli('send', pane, data=b'private-output')
        self.cli('wait-output', pane, '3', '--screen', 'private-output')
        address = json.loads(self.cli('address', pane))
        owner = address['target']['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        schema = json.loads(self.cli('describe', '--schema', 'observe', *guard))
        self.assertEqual(schema['$schema'], 'https://json-schema.org/draft/2020-12/schema')
        self.cli('describe', '--schema', 'observe', *guard[:-1], 'a' * 32, failure='Stale')
        before = self.status(pane)
        journal = self.cli('journal')
        snapshot = self.events()
        advertised = {}
        for variant in schema['oneOf']:
            props = variant['properties']
            kind, = props['scope']['required']
            if 'preview' in props:
                continue  # revision-bound reviews are exercised with split tabs below
            if kind == 'operation' or 'wait' not in props or props['wait']['properties']['until']['const'] in ('exit', 'drain'):
                advertised.setdefault(kind, set()).update(props['capability']['enum'])
        self.assertEqual(set(advertised), {'host', 'space', 'task', 'tab', 'operation', 'reference'})
        self.assertEqual(advertised['reference'], {'layout.folder', 'gents.link'})
        references = {}
        requests = {}
        for kind, selection in [('host', []), ('space', ['space:' + address['space']]),
                                ('operation', ['operation:' + OP]),
                                ('task', ['task:' + address['task'], '--target', json.dumps(address['target'])])]:
            report = json.loads(self.cli('describe', '--examples', *selection, *guard))
            issued = {}
            for name, example in report['examples'].items():
                if 'request' not in example:
                    continue
                request = example['request']
                self.assertEqual((request['version'], request['capability']), (1, name))
                scope, = request['scope']
                self.assertNotIn(name, {'terminal.input', 'run.open', 'run.stop', 'tab.end', 'tab.edit', 'pane.transfer', 'pane.arrange'})
                if scope == 'reference':
                    self.assertEqual(kind, 'task')
                    pin = dict(instance=owner, task=address['task'], target=address['target'])
                    self.assertEqual(request, dict(version=1, capability=name, scope=dict(reference=pin)))
                    self.assertEqual(json.loads(self.cli('observe', data=json.dumps(request).encode(), failure='Missing')),
                                     {'refused': 'missing'})
                    references[name] = request
                    continue
                self.assertFalse(name.startswith('gents.'))
                if 'preview' in request:
                    self.assertEqual(scope, 'tab')
                    expected = {'tab.inspect': dict(kind='park', revision='1'),
                                'pane.split': dict(kind='split', revision='1', anchor=pane, side='right')}
                    self.assertEqual(request['preview'], expected[name])
                    self.assertEqual(request['scope']['tab'], dict(instance=owner, id=address['tab']))
                    continue
                if scope == 'tab':
                    self.assertEqual(kind, 'task')
                    self.assertEqual(advertised[scope], {name})
                    self.assertEqual(request['scope']['tab'], dict(instance=owner, id=address['tab']))
                    continue
                if scope != kind:
                    self.assertEqual(request, requests['host'][name])
                    continue
                issued[name] = request
                payload = json.dumps(request).encode()
                for secret in (b'private-output', b'private-purpose', bytes(self.root), b'writer'):
                    self.assertNotIn(secret, payload)
                result = json.loads(self.cli('observe', data=payload))
                if name in ('task.resolve', 'task.references', 'terminal.controls', 'space.list', 'storage.stage', 'project.inspect',
                            'pane.history', 'output.wait', 'output.bells', 'operation.receipt', 'program.evidence'):
                    self.assertEqual(result, json.loads(self.cli(*shlex.split(example['command'])[1:])))
                if name == 'run.folders':
                    self.assertEqual(kind, 'task')
                    self.assertEqual(result['target'], address['target'])
                    self.assertEqual(result['starting'], str(self.root))
                    self.assertEqual(result['leader']['cwd'], str(self.root))
                if name == 'run.resources' and kind == 'task':
                    self.assertEqual(result['status']['target'], address['target'])
                    self.assertIn('sample', result)
            self.assertEqual(set(issued), advertised[kind])
            requests[kind] = issued
        self.assertEqual(set(references), advertised['reference'])
        lookup = references['gents.link']
        for method in ['gents.message', 'gents.inbox', 'gents.continuation', 'gents.link_check', 'gents.request_check', 'gents.session_links',
                       'task.resolve', 'pane.history']:
            self.cli('observe', data=json.dumps(dict(lookup, capability=method)).encode(), failure='Unsupported')
        for method in references:
            self.cli('observe', data=json.dumps(dict(requests['task']['task.resolve'], capability=method)).encode(), failure='Unsupported')
        self.cli('observe', data=json.dumps(dict(lookup, page=dict(after=snapshot['resume'], waitMs=0))).encode(), failure='Invalid')
        self.cli('observe', data=json.dumps(dict(lookup, scope=dict(reference=dict(task=address['task'], target=address['target'])))).encode(), failure='Invalid')
        self.assertEqual(self.status(pane), before)
        self.assertEqual(self.events('--after', snapshot['resume'])['events'], [])
        self.assertEqual(self.cli('journal'), journal)
        task = requests['task']['task.resolve']
        pin = task['scope']['task']
        altered = dict(pin, target=dict(pin['target'], occupant='4'))
        self.cli('observe', data=json.dumps(dict(task, scope=dict(task=altered))).encode(), failure='Stale')
        other = self.cli('space-new', 'Elsewhere')
        space = requests['space']['space.list']
        self.cli('observe', data=json.dumps(space).encode(), failure='Stale')
        processes = requests['space']['run.processes']
        self.cli('observe', data=json.dumps(processes).encode(), failure='Stale')
        self.cli('observe', data=json.dumps(dict(processes, scope=dict(host=owner))).encode(), failure='Unsupported')
        for request in (space, requests['task']['run.processes'], requests['host']['storage.stage']):
            self.cli('observe', data=json.dumps(dict(request, state='open')).encode(), failure='Invalid')
        for state in ('ended', '', 'Open', None, False, '--instance'):
            self.cli('observe', data=json.dumps(dict(processes, state=state)).encode(), failure='Invalid')
        layout = json.loads(self.cli('tabs'))['layout']
        self.cli('move', address['tab'], '1', address['space'], other, layout['revision'])
        moved = json.loads(self.cli('observe', data=json.dumps(task).encode()))
        self.assertEqual((moved['space'], moved['target']), (other, address['target']))
        self.assertEqual(self.status(pane)['grants'], before['grants'])
        (self.root / 'state/gentrix/layouts').chmod(0o750)
        self.cli('open', failure='StorageBlocked')
        self.cli('observe', data=json.dumps(requests['host']['project.inspect']).encode(), failure='StorageBlocked')
        restricted = json.loads(self.cli('describe', '--schema', 'observe'))
        self.assertNotIn('project.inspect', json.dumps(restricted))
        self.assertNotIn('operation.receipt', json.dumps(restricted))
        for method, read in references.items():
            self.assertNotIn(method, json.dumps(restricted))
            self.cli('observe', data=json.dumps(read).encode(), failure='StorageBlocked')
        for request in requests['operation'].values():
            self.cli('observe', data=json.dumps(request).encode(), failure='StorageBlocked')
        self.assertNotIn('operation', {v['properties']['scope']['required'][0] for v in restricted['oneOf']})
        self.assertEqual(json.loads(self.cli('describe', '--examples', 'operation:' + OP, *guard))['examples'], {})
        self.assertEqual(json.loads(self.cli('observe', data=json.dumps(requests['host']['storage.stage']).encode())),
                         {'storage': {'fault': 'access', 'stage': 'request'}})
        limits = json.loads(self.cli('observe', data=json.dumps(requests['host']['host.capacity']).encode()))
        self.assertEqual(limits, json.loads(self.cli('health', '--limits', *guard)))
        self.assertEqual((limits['instance'], limits['tasks'], limits['panes']['used']), (owner, 1, 1))
        self.assertNotIn(pane, json.dumps(limits))
        self.assertNotIn('private-', json.dumps(limits))
        components = json.loads(self.cli('observe', data=json.dumps(requests['host']['host.components']).encode()))
        self.assertEqual(components['instance'], owner)
        self.assertEqual(components['node']['version'], components['clientVersion'])
        self.assertEqual(components['keeper']['version'], components['clientVersion'])
        self.assertNotIn('diagnostics', components)
        self.assertEqual(components['negotiation']['missing'], [])
        self.assertGreater(components['negotiation']['negotiated'], 0)

    def test_json_tab_previews_pin_both_sides_without_applying_a_layout_or_reserving_an_operation(self):
        first = self.cli('open', '--purpose', 'private-job', '--', '/bin/cat')
        second = self.cli('split', first, 'below', '1', '--', '/bin/cat')
        other = self.cli('open', '--', '/bin/cat')
        address = json.loads(self.cli('address', second))
        owner, tab = address['target']['instance'], address['tab']
        dest = json.loads(self.cli('address', other))['tab']
        scope = dict(tab=dict(instance=owner, id=tab))
        args = ('describe', '--examples', 'task:' + address['task'], '--target', json.dumps(address['target']))
        def examples():
            return {name: value['request'] for name, value in json.loads(self.cli(*args))['examples'].items()
                    if 'preview' in value.get('request', {})}
        def observe(req, failure=None):
            return self.cli('observe', data=json.dumps(req).encode(), failure=failure)
        def preview(method, kind, revision='2', **fields):
            return dict(version=1, capability=method, scope=scope, preview=dict(kind=kind, revision=revision, **fields))
        def state():
            return (json.loads(self.cli('tabs'))['layout'], self.cli('journal'),
                    [(s['target'], s['pid'], s['grants']) for s in json.loads(self.cli('list'))])
        rotate = preview('pane.arrange', 'rotate')
        park = preview('tab.inspect', 'park')
        fresh = preview('pane.transfer', 'newTab', pane=second)
        before = state()
        cursor = self.events()['resume']
        split = preview('pane.split', 'split', anchor=second, side='right')
        self.assertEqual(examples(), {'tab.inspect': park, 'pane.arrange': rotate, 'pane.transfer': fresh, 'pane.split': split})
        self.assertNotIn('private-job', json.dumps(examples()))
        self.assertEqual(json.loads(observe(park)), json.loads(self.cli('park-review', tab, '2')))
        swap = preview('pane.arrange', 'swap', first=first, second=second)
        for direct, request in [(('rotate',), rotate), (('swap', first, second), swap)]:
            self.assertEqual(observe(request), self.cli('arrange-review', tab, '2', *direct))
        for side in ('left', 'right', 'above', 'below'):
            place = preview('pane.arrange', 'place', pane=first, anchor=second, side=side)
            self.assertEqual(observe(place), self.cli('arrange-review', tab, '2', 'place', first, side, second))
            request = preview('pane.split', 'split', anchor=second, side=side)
            pair = json.loads(observe(request))
            self.assertEqual(pair, json.loads(self.cli('split-review', tab, '2', second, side)))
            order = ['new', 'anchor'] if side in ('left', 'above') else ['anchor', 'new']
            axis = 'horizontal' if side in ('left', 'right') else 'vertical'
            self.assertEqual(pair, dict(before=before[0]['tabs'][0], space=address['space'], project=None,
                                       task=address['task'], layoutRevision=before[0]['revision'],
                                       placement=dict(tab=tab, expected='2', anchor=address['target'], side=side),
                                       after=dict(revision='3', axis=axis, children=order)))
        observe(preview('pane.split', 'split', anchor=other, side='left'), 'Stale')
        new = json.loads(observe(fresh))
        self.assertIsNone(new['before']['destination'])
        self.assertEqual(new['after']['destination']['root'], address['target'])
        self.cli('receipt', new['request']['operation'], '--instance', owner['boot'], owner['keeper'], failure='Missing')
        beside = preview('pane.transfer', 'beside', pane=second, destination=dict(tab=dest, revision='1'),
                         anchor=other, side='above')
        joined = json.loads(observe(beside))
        direct = json.loads(self.cli('move-pane-review', tab, '2', second, 'beside', dest, '1', other, 'above'))
        self.assertNotEqual(joined['request'].pop('operation'), direct['request'].pop('operation'))
        self.assertEqual(joined, direct)
        self.assertFalse(joined['request']['retire'])
        observe(preview('pane.arrange_history', 'undo'), 'Missing')
        self.assertEqual(state(), before)
        self.assertEqual(self.events('--after', cursor)['events'], [])
        self.cli('split', other, 'left', '1', '--', '/bin/cat')
        observe(beside, 'Stale')
        self.assertEqual(observe(rotate), self.cli('arrange-review', tab, '2', 'rotate'))
        self.cli('arrange', tab, '2', '--operation', OP, 'rotate')
        for stale in (rotate, park, fresh, swap, split):
            observe(stale, 'Stale')
        undo = preview('pane.arrange_history', 'undo', '3')
        self.assertEqual(observe(undo), self.cli('arrange-review', tab, '3', 'undo'))
        self.cli('arrange', tab, '3', 'undo', OP)
        observe(undo, 'Stale')
        redo = preview('pane.arrange_history', 'redo', '4')
        self.assertEqual(observe(redo), self.cli('arrange-review', tab, '4', 'redo'))
        self.cli('park', tab, '4', 'unlimited')
        self.assertEqual(examples(), {})
        observe(preview('pane.arrange', 'rotate', '5'), 'Conflict')
        observe(preview('pane.split', 'split', '5', anchor=second, side='below'), 'Busy')

    def test_json_tab_previews_refuse_mixed_actions_unpinned_ids_and_storage_loss(self):
        pane = self.cli('open', '--', '/bin/cat')
        peer = self.cli('split', pane, 'right', '1', '--', '/bin/cat')
        address = json.loads(self.cli('address', pane))
        owner = address['target']['instance']
        args = ('describe', '--examples', 'task:' + address['task'], '--target', json.dumps(address['target']))
        req = json.loads(self.cli(*args))['examples']['pane.arrange']['request']
        place = dict(kind='place', revision='2', pane=pane, anchor=peer, side='below')
        def refuse(request, reason='Invalid'):
            raw = request if isinstance(request, bytes) else json.dumps(request).encode()
            self.assertEqual(json.loads(self.cli('observe', data=raw, failure=reason))['refused'],
                             'storage_blocked' if reason == 'StorageBlocked' else reason.lower())
        journal = self.cli('journal')
        for value in (None, {}, 'rotate', dict(place, revision=2), dict(place, revision='02'), dict(place, side='top'),
                      dict(place, side={'left': None}), dict(place, pane='task:' + address['task']),
                      dict(place, anchor='label:peer'), dict(place, operation=OP), dict(place, kind='apply'),
                      dict(place, kind='swap'), dict(place, anchor='0' * 32), dict(kind='rotate'),
                      dict(kind='rotate', revision='2', focus=True)):
            refuse(dict(req, preview=value))
        for patch in (dict(capability='terminal.input'), dict(capability='pane.transfer'), dict(scope=dict(host=owner)),
                      dict(wait=dict(until='tab', seconds=0)), dict(page=dict(after=self.events()['resume'], waitMs=0)),
                      dict(scope=dict(task=dict(id=address['task'], target=address['target'])))):
            refuse(dict(req, **patch))
        pair = dict(kind='split', anchor=peer, revision='2', side='right')
        split = dict(req, capability='pane.split', preview=pair)
        for patch in (dict(side={'right': None}), dict(side='window'), dict(anchor='label:peer'),
                      dict(pane=pane), dict(program='/bin/true'), dict(operation=OP), dict(cwd='/'), dict(focus=False)):
            refuse(dict(split, preview=dict(pair, **patch)))
        refuse(dict(split, capability='pane.arrange'))
        group = dict(kind='placeGroup', revision='2', pane=pane, side='above', fork='2')
        grouped = dict(req, capability='pane.arrange_group', preview=group)
        for patch in (dict(fork=2), dict(fork='02'), dict(fork='1'), dict(fork='0'), dict(fork='+2'),
                      dict(fork='18446744073709551616'), dict(anchor=peer), dict(side='top'), dict(side={'above': None}),
                      dict(operation=OP), dict(focus=False), dict(input='x'), dict(kind='place')):
            refuse(dict(grouped, preview=dict(group, **patch)))
        refuse(dict(grouped, capability='pane.arrange'))
        refuse(dict(grouped, scope=dict(host=owner)))
        refuse(dict(split, scope=dict(task=dict(id=address['task'], target=address['target']))))
        refuse(json.dumps(req).encode().replace(b'"revision":', b'"revision":"2","revision":'))
        refuse(dict(req, scope=dict(tab=dict(id=address['tab'], instance=dict(owner, keeper='a'*32)))), 'Stale')
        self.assertEqual(self.cli('journal'), journal)
        (self.root / 'state/gentrix/layouts').chmod(0o750)
        self.cli('open', failure='StorageBlocked')
        refuse(req, 'StorageBlocked')
        refuse(split, 'StorageBlocked')
        refuse(grouped, 'StorageBlocked')
        self.cli('split-review', address['tab'], '2', peer, 'right', failure='StorageBlocked')
        refuse(dict(req, capability='tab.inspect', preview=dict(kind='park', revision='2')), 'StorageBlocked')
        self.assertNotIn('preview', json.dumps(json.loads(self.cli('describe', '--schema', 'observe'))['oneOf']))
        self.assertNotIn('tab.inspect', json.loads(self.cli(*args))['examples'])

    def test_receipt_read_distinguishes_a_recorded_refusal_from_a_refused_lookup(self):
        owner = self.events()['snapshot']['layout']['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        self.cli('receipt', OP, failure='Gentrix · local runtime')
        self.cli('describe', '--examples', 'operation:' + OP, failure='Gentrix · local runtime')
        report = json.loads(self.cli('describe', '--examples', 'operation:' + OP, *guard))
        self.assertEqual(report['scope'], dict(operation=OP))
        query = report['examples']['operation.receipt']['request']
        exit_read = report['examples']['program.exit']['request']
        drain_read = report['examples']['program.wait']['request']
        close_read = report['examples']['events.subscribe']['request']
        self.assertEqual(close_read, dict(query, capability='events.subscribe', wait=dict(until='pane', seconds=0)))
        self.assertEqual(query, dict(version=1, capability='operation.receipt', scope=dict(operation=dict(instance=owner, id=OP))))
        def read(request, failure=None):
            return json.loads(self.cli('observe', data=json.dumps(request).encode(), failure=failure))
        before = self.cli('journal')
        self.assertEqual(read(query, 'Missing'), {'refused': 'missing'})
        self.assertEqual(read(exit_read, 'Missing'), {'refused': 'missing'})
        self.assertEqual(read(drain_read, 'Missing'), {'refused': 'missing'})
        self.assertEqual(read(close_read, 'Missing'), {'refused': 'missing'})
        for method, until in [('events.subscribe', 'tab'), ('output.wait', 'bytes'), ('output.bells', 'bells')]:
            self.assertEqual(read(dict(query, capability=method, wait=dict(until=until, seconds=0)), 'Invalid'), {'refused':'invalid'})
        self.assertEqual(read(dict(query, capability='run.inspect'), 'Unsupported'), {'refused': 'unsupported'})
        self.assertEqual(read(dict(query, scope=dict(host=owner)), 'Unsupported'), {'refused': 'unsupported'})
        self.assertEqual(read(dict(query, wait=dict(until='exit', seconds=0)), 'Invalid'), {'refused': 'invalid'})
        for bad in ['0' * 32, 'a' * 31, 'F' * 32, OP + ' --cancel']:
            self.assertEqual(read(dict(query, scope=dict(operation=dict(instance=owner, id=bad))), 'Invalid'), {'refused': 'invalid'})
        self.assertEqual(self.cli('journal'), before)
        with self.assertRaises(EOFError):
            self.connect(['run.inspect'])(receipt=dict(operation=OP))
        with self.assertRaises(EOFError):
            self.connect(['operation.receipt'])(inspect=dict(operation=OP))
        self.cli('open', '--operation', OP, '--', '/nonexistent/gentrix-test', failure='LaunchFailed')
        self.assertEqual(read(query), dict(instance=owner, operation=OP, state='published', outcome={'refused': 'launch_failed'}))
        self.assertEqual(self.connect(['operation.receipt'])(receipt=dict(operation=OP)), {'recorded_refusal': 'launch_failed'})
        for request in (exit_read, drain_read, close_read):
            self.assertEqual(read(request, 'LaunchFailed'), {'recorded_refusal': 'launch_failed'})
        self.cli('inspect', OP, failure='LaunchFailed')
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_operation_wait_recovers_the_published_target_not_a_name_or_new_foreground(self):
        pane = self.cli('open', '--operation', OP, '--purpose', 'same', '--', '/bin/sh', '-c', 'read line; kill -TERM $$')
        other = self.cli('open', '--purpose', 'same', '--', '/bin/true')
        self.cli('wait', other, '3')
        target = self.status(pane)['target']
        owner = target['instance']
        pin = ['--instance', owner['boot'], owner['keeper']]
        ref = 'operation:' + OP
        self.cli('wait', '--observe', ref, '0', '--exit', failure='Gentrix')
        self.cli('wait', ref, '0', *pin, failure='Gentrix')
        self.cli('wait', '--observe', ref, '0', *pin[:-1], 'e'*32, failure='Stale')
        self.cli('wait', '--observe', ref, '0', '--target', json.dumps(self.status(other)['target']), *pin, failure='Stale')
        close = ['wait-close', '--observe', '--pane', ref, '0']
        self.cli(*close, failure='Gentrix')
        self.cli('wait-close', '--pane', ref, '0', *pin, failure='Gentrix')
        self.cli('wait-close', '--observe', '--pane', 'operation:' + '0'*32, '0', *pin, failure='invalid OperationId')
        for guard in [pin[:-1] + ['e'*32], ['--target', json.dumps(dict(target, occupant='4')), *pin]]:
            self.assertEqual(json.loads(self.cli(*close, *guard, failure='Stale')), {'refused':'stale'})
        before = self.status(pane)
        stop(self.node)
        self.node = self.service('gentrix-node')
        examples = json.loads(self.cli('describe', '--examples', ref, *pin))['examples']
        current = self.cli('journal')
        for name, until in [('program.exit', 'exit'), ('program.wait', 'drain')]:
            example = examples[name]
            args = shlex.split(example['command'])[1:]
            self.assertEqual(args, ['wait', '--observe', ref, '0', *(['--exit'] if until == 'exit' else []), *pin])
            status = json.loads(self.cli(*args))
            self.assertEqual(status, dict(until=until, observed=False, target=target, exit=None, eof=False))
            self.assertEqual(json.loads(self.cli('observe', data=json.dumps(example['request']).encode())), status)
        preview = examples['events.subscribe']
        self.assertEqual(shlex.split(preview['command']), ['gentrix', *close, *pin])
        pending = dict(until='pane', observed=False, target=target, instance=owner,
                       operation=None, closure=None, tab=json.loads(self.cli('address', pane))['tab'])
        self.assertEqual(json.loads(self.cli('observe', data=json.dumps(preview['request']).encode())), pending)
        self.assertEqual(self.status(pane), before)
        self.assertEqual(self.cli('journal'), current)
        waiter = sp.Popen([BIN / 'gentrix', 'wait', '--status', ref, '10', '--exit', *pin],
                          env=self.env, cwd=self.root, stdout=sp.PIPE, stderr=sp.DEVNULL)
        self.addCleanup(stop, waiter)
        self.assertFalse(select.select([waiter.stdout], [], [], .1)[0])
        self.cli('send', pane, data=b'end\n')
        observed = json.loads(waiter.communicate(timeout=3)[0])
        self.assertEqual((waiter.returncode, observed['exit'], observed['target']), (143, -15, target))
        original = json.loads(self.cli('wait', '--observe', ref, '3', *pin))
        self.assertTrue(original['observed'] and original['eof'])
        self.assertEqual(original['exit'], -15)
        held = json.loads(self.cli('park', json.loads(self.cli('address', pane))['tab'], '1', 'unlimited'))['changed']
        op = held['hold']['operation']
        self.assertEqual(json.loads(self.cli('wait', '--observe', 'operation:' + op, '0', *pin, failure='Invalid')), {'refused':'invalid'})
        self.assertEqual(json.loads(self.cli(*close, *pin)), pending)
        self.assertEqual(json.loads(self.cli('wait-close', '--observe', '--pane', 'operation:' + op, '0', *pin,
                                            failure='Invalid')), {'refused':'invalid'})
        self.assertEqual(json.loads(self.cli('wait', '--observe', ref, '0', *pin)), original)
        self.assertEqual(json.loads(self.cli('parked'))['layout']['tabs'][0]['hold']['operation'], op)

    def test_json_observations_reject_ambiguous_input_mixed_scopes_and_unsafe_files(self):
        requests = json.loads(self.cli('describe', '--examples'))['examples']
        host = requests['project.inspect']['request']
        owner = host['scope']['host']
        payload = json.dumps(host).encode()
        private = self.root / 'one request.json'
        private.write_bytes(payload)
        private.chmod(0o600)
        self.assertEqual(self.cli('observe', '--file', private, data=b'not JSON'), '[]')
        self.assertEqual(self.cli('observe', data=payload.ljust(4096)), '[]')
        def refuse(reason, body=payload, *args):
            result = self.cli('observe', *args, data=body, failure=reason)
            self.assertEqual(json.loads(result), {'refused': reason.lower()})
        for invalid in (b'', b'[]', b'null', b'\xff', payload + payload, b'{"version":1,' + payload[1:],
                        payload.replace(b'"boot":', b'"boot":"' + owner['boot'].encode() + b'","boot":'),
                        json.dumps([1, 'project.inspect', host['scope']]).encode(),
                        json.dumps(dict(host, args=['--', 'touch', 'ran'])).encode(),
                        json.dumps(dict(host, scope=dict(host=owner, task={}))).encode(),
                        json.dumps(dict(host, scope=dict(host=dict(owner, keeper='0' * 32)))).encode(),
                        json.dumps(dict(host, scope=dict(task=dict(id='a' * 32)))).encode()):
            refuse('Invalid', invalid)
        for method in ('terminal.input', 'run.open', 'build', 'gents.inbox', 'pane.capture', 'space.list', 'observe', 'jobs'):
            refuse('Unsupported', json.dumps(dict(host, capability=method)).encode())
        refuse('Unsupported', json.dumps(dict(host, version=2)).encode())
        refuse('Stale', json.dumps(dict(host, scope=dict(host=dict(owner, keeper='f' * 32)))).encode())
        refuse('Exhausted', payload.ljust(4097))
        private.chmod(0o640)
        refuse('Denied', payload, '--file', private)
        private.chmod(0o600)
        linked = self.root / 'link'
        linked.symlink_to(private)
        fifo = self.root / 'pipe'
        os.mkfifo(fifo, 0o600)
        for path in [linked, fifo, self.root, self.root / 'missing']:
            refuse('Denied', payload, '--file', path)
        private.write_bytes(payload.ljust(4097))
        refuse('Exhausted', payload, '--file', private)
        private.write_bytes(payload)
        os.link(private, self.root / 'another')
        refuse('Denied', payload, '--file', private)
        self.assertEqual(self.cli('list'), '[]')
        stop(self.node)
        self.cli('observe', data=payload, failure='cannot connect')
        self.cli('list', failure='cannot connect')

    def test_json_waits_bind_the_predicate_timeout_and_exact_task_or_original_tab(self):
        pane = self.cli('open', '--', '/bin/cat')
        other = self.cli('open', '--', '/bin/cat')
        address = json.loads(self.cli('address', pane))
        examples = json.loads(self.cli('describe', '--examples', 'task:' + address['task'],
                                       '--target', json.dumps(address['target'])))['examples']
        poll = examples['program.exit']['request']
        task = poll['scope']
        tab = examples['events.subscribe']['request']
        progress = examples['output.wait']['request']
        def observe(request, failure=None):
            return json.loads(self.cli('observe', data=json.dumps(request).encode(), failure=failure))
        before = self.status(pane)
        self.assertEqual(observe(poll), dict(until='exit', target=address['target'], observed=False, exit=None, eof=False))
        self.assertFalse(observe(dict(poll, wait=dict(until='exit', seconds=1)))['observed'])
        self.assertFalse(observe(dict(tab, wait=dict(until='tab', seconds=0)))['observed'])
        self.assertFalse(observe(dict(tab, scope=task, wait=dict(until='pane', seconds=0)))['observed'])
        mark = observe(progress)['resume']
        wrong = json.loads(self.cli('output-cursor', other))['resume']
        for altered in [dict(poll, wait=wait) for wait in [None, {}, dict(seconds=0), dict(until='exit'),
                          dict(until='exit', seconds=86401), dict(until='exit', seconds=-1),
                          dict(until='exit', seconds='1'), dict(until='exit', seconds=0, after=mark),
                          dict(until='exit', seconds=0, after=None), dict(until='drain', seconds=0),
                          dict(until='screen', seconds=0, text='secret')]] + [
                dict(poll, scope=tab['scope']), dict(tab, wait=dict(until='pane', seconds=0)),
                dict(tab, scope=task, wait=dict(until='tab', seconds=0)),
                dict(tab, page=dict(after='unused', waitMs=0), wait=dict(until='tab', seconds=0)),
                dict(progress, wait=dict(until='bytes', seconds=0)), dict(progress, wait=dict(until='bytes', seconds=0, after='invalid'))]:
            self.assertEqual(observe(altered, 'Invalid'), {'refused': 'invalid'})
        for cursor, reason in [(wrong, 'Stale'), (mark.rsplit(':', 1)[0] + ':999999', 'Gap')]:
            req = dict(progress, wait=dict(until='bytes', seconds=0, after=cursor))
            self.assertEqual(observe(req, reason), {'refused': reason.lower()})
        self.assertEqual(self.status(pane), before)
        self.assertEqual(len(json.loads(self.cli('list'))), 2)

    def test_json_text_wait_requires_explicit_private_input_after_checking_the_entire_pin(self):
        pane = self.cli('open', '--grid', '16x2', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, 'private  pattern界\r\n--stdin'.encode())
assert os.read(0, 1) == b'!'
os.write(1, b'\r\nclosed')
''')
        self.cli('wait-output', pane, '3', '--screen', '--stdin')
        before = self.status(pane)
        addr = json.loads(self.cli('address', pane))
        task = dict(id=addr['task'], target=addr['target'])
        options = dict(line=True, physical=False)
        screen = dict(until='screen', seconds=0, stdin=options)
        request = dict(version=1, capability='output.wait', scope=dict(task=task), wait=screen)
        path = self.root / 'wait request.json'
        path.touch(mode=0o600)
        def save(req):
            path.write_text(json.dumps(req))
        args = ['observe', '--file', path, '--pattern-stdin']
        def refuse_without_input(req, reason='Invalid', command=args):
            save(req)
            with sp.Popen([BIN / 'gentrix', *command], cwd=self.root, env=self.env, stdin=sp.PIPE,
                          stdout=sp.PIPE, stderr=sp.PIPE) as reader:
                try:
                    self.assertNotEqual(reader.wait(timeout=3), 0)
                finally:
                    if reader.poll() is None:
                        reader.kill()
                self.assertIn(reason, reader.stderr.read().decode())
                self.assertEqual(json.load(reader.stdout), {'refused': reason.lower()})
        refuse_without_input(request, command=args[:-1])
        refuse_without_input(request, command=['observe', '--pattern-stdin'])
        self.cli('observe', data=json.dumps(request).encode(), failure='Invalid')
        for bad in [dict(request, capability='program.exit'), dict(request, scope=dict(host=addr['target']['instance'])),
                    dict(request, page=dict(waitMs=0, after='x')), dict(request, wait=dict(until='exit', seconds=0), capability='program.exit'),
                    {k:v for k,v in request.items() if k != 'wait'}]:
            refuse_without_input(bad)
        for bad in [dict(screen, stdin=None), dict(screen, stdin=[True, False]), dict(screen, text='secret'),
                    dict(screen, after='unused'), dict(screen, seconds=86401), dict(screen, stdin=dict(line=True)),
                    dict(screen, stdin=dict(options, text='secret')), dict(screen, stdin=dict(options, rows=1)),
                    dict(screen, stdin=dict(options, rows=None)), dict(screen, stdin=dict(options, physical=0)),
                    dict(screen, until='recent'), *[dict(screen, until='recent', stdin=dict(options, rows=n))
                                                   for n in (0, 65, -1, '1', None)]]:
            refuse_without_input(dict(request, wait=bad))
        for wrong in [dict(addr['target'], occupant='2'), dict(addr['target'], instance=dict(addr['target']['instance'], keeper='b'*32))]:
            refuse_without_input(dict(request, scope=dict(task=dict(task, target=wrong))), 'Stale')
        path.chmod(0o640)
        refuse_without_input(request, 'Denied')
        path.chmod(0o600)
        save(request)
        for data, reason in [(b'', '1..4096'), (b'x'*4097, '1..4096'), (b'word\n', '1..4096'),
                             (b'\x1b', '1..4096'), (b'\xff', 'UTF-8')]:
            self.cli(*args, data=data, failure=reason)
        self.assertEqual(json.loads(self.cli(*args, data=b'x'*4096))['outcome'], 'deadline')
        self.assertTrue(json.loads(self.cli(*args, data=b'--stdin'))['observed'])
        pattern = 'private  pattern界'.encode()
        self.assertFalse(json.loads(self.cli(*args, data=pattern))['observed'])
        for rows, physical in [(1, False), (64, True)]:
            save(dict(request, wait=dict(screen, until='recent', stdin=dict(options, rows=rows, physical=physical))))
            reply = self.cli(*args, data=pattern)
            self.assertNotIn('private', reply)
            observed = json.loads(reply)
            self.assertEqual((observed['observed'], observed['physical'], observed['line']), (not physical, physical, True))
        self.assertEqual(self.status(pane), before)
        self.cli('send', pane, data=b'!')
        self.cli('wait', pane, '3')
        save(request)
        self.assertEqual(json.loads(self.cli(*args, data=b'closed'))['outcome'], 'match')
        self.assertEqual(json.loads(self.cli(*args, data=b'missing'))['outcome'], 'eof')

    def test_json_event_pages_never_widen_an_empty_interval_or_lose_their_issuer(self):
        pane = self.cli('open', '--', '/bin/cat')
        other = self.cli('open', '--', '/bin/cat')
        address = json.loads(self.cli('address', pane))
        tab, owner = address['tab'], address['target']['instance']
        sibling = json.loads(self.cli('address', other))['tab']
        def snapshot(*args):
            return json.loads(self.cli('describe', '--examples', *args))['examples']['events.subscribe']['request']
        def observe(request, failure=None):
            return json.loads(self.cli('observe', data=json.dumps(request).encode(), failure=failure))
        host = snapshot()
        local = snapshot('task:' + address['task'], '--target', json.dumps(address['target']))
        before = self.status(pane)
        cut = observe(local)
        self.assertNotIn(other, str(cut))
        self.assertEqual(cut['next'], dict(local, page=dict(after=cut['resume'], waitMs=0)))
        self.assertEqual(cut['snapshot']['cursor']['tab'], tab)
        self.assertEqual(cut['events'], [])
        all_tabs = observe(host)
        self.assertIn(other, str(all_tabs['snapshot']))
        self.assertEqual(all_tabs['next']['scope'], {'host': owner})
        wrong = dict(local, scope=dict(tab=dict(instance=owner, id='f' * 32)))
        self.assertEqual(observe(wrong, 'Missing'), {'refused': 'missing'})
        for request in [dict(host, page=cut['next']['page']), dict(local, page=all_tabs['next']['page']),
                        dict(local, page=dict(after=all_tabs['resume'], waitChange=True)),
                        dict(cut['next'], scope=dict(tab=dict(instance=owner, id=sibling))),
                        dict(local, page=dict(after='e' * 32 + ':1:' + tab, waitMs=0))]:
            self.assertEqual(observe(request, 'Stale'), {'refused': 'stale'})
        for page in [None, {}, dict(waitMs=0), dict(after=cut['resume']), dict(after='bad', waitMs=0),
                     dict(after=cut['resume'], waitMs=5001), dict(after=cut['resume'], waitMs=-1),
                     dict(after=cut['resume'], waitChange=False), dict(after=cut['resume'], waitChange=1),
                     dict(after=cut['resume'], waitChange=True, waitMs=None), dict(after=cut['resume'], waitMs=0, waitChange=None),
                     dict(after=cut['resume'], waitChange=True, waitMs=0), dict(waitChange=True),
                     dict(after=cut['resume'], waitMs=0, secret='unused')]:
            self.assertEqual(observe(dict(local, page=page), 'Invalid'), {'refused': 'invalid'})
        self.assertEqual(observe(dict(all_tabs['next'], capability='storage.stage'), 'Invalid'), {'refused': 'invalid'})
        self.cli('resize', other, '94', '26')
        continuation = cut['next']
        continuation['page']['waitMs'] = 5
        quiet = observe(continuation)
        self.assertEqual(quiet['events'], [])
        self.assertIsNone(quiet['snapshot'])
        self.assertEqual(quiet['next'], dict(local, page=dict(after=quiet['resume'], waitMs=5)))
        self.assertNotIn(other, str(quiet))
        changed = observe(all_tabs['next'])
        self.assertEqual([e['tab'] for e in changed['events']], [sibling])
        self.assertEqual(changed['next']['scope'], host['scope'])
        stop(self.node)
        self.node = self.service('gentrix-node')
        peer = self.cli('split', pane, 'right', '1', '--', '/bin/cat')
        hit = observe(quiet['next'])
        self.assertEqual(hit['next']['page']['waitMs'], 5)
        self.assertEqual(hit['next']['page']['after'], hit['resume'])
        self.assertEqual(hit['events'][0]['activity']['opened']['program']['target']['pane'], peer)
        self.assertEqual(hit['events'][0]['sequence'], hit['explanations'][0]['sequence'])
        self.assertEqual(observe(hit['explanations'][0]['receipt'])['outcome']['opened'], self.status(peer)['target'])
        self.assertNotIn(other, str(hit))
        self.assertEqual(observe(quiet['next']), hit)
        change = dict(local, page=dict(after=quiet['resume'], waitChange=True))
        self.assertEqual(observe(change), dict(hit, next=dict(local, page=dict(after=hit['resume'], waitChange=True))))
        self.assertEqual(observe(hit['next'])['events'], [])
        self.assertEqual(self.status(pane)['grants'], before['grants'])
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        for request in [host, local, hit['next'], change]:
            self.assertEqual(observe(request, 'Stale'), {'refused': 'stale'})

    def test_tab_process_filter_never_widens_a_pinned_space_observation(self):
        first = self.cli('open', '--', '/bin/cat')
        split = self.cli('split', first, 'right', '1', '--', '/bin/cat')
        peer = self.cli('open', '--', '/bin/cat')
        other = self.cli('open', '--space', self.cli('space-new', 'Other'), '--', '/bin/cat')
        place = json.loads(self.cli('address', first))
        tab = place['tab']
        before = self.cli('journal'), self.cli('list')
        def requests():
            return json.loads(self.cli('describe', '--examples', 'space:' + place['space']))['examples']
        def read(req, failure=None):
            return json.loads(self.cli('observe', data=json.dumps(req).encode(), failure=failure))
        examples = requests()
        req = dict(examples['run.processes']['request'], tab=tab)
        result = read(req)
        self.assertEqual((result['tab'], result['eligible'], result['scanned']), (tab, 2, 2))
        self.assertEqual([r['target']['pane'] for r in result['results']], [first, split])
        self.assertNotIn(peer, json.dumps(result))
        self.assertNotIn(other, json.dumps(result))
        self.assertEqual(read(dict(req, state='open'))['eligible'], 2)
        read(dict(req, state='parked'), 'Stale')
        read(dict(req, tab=json.loads(self.cli('address', other))['tab']), 'Stale')
        read(dict(req, tab='f' * 32), 'Missing')
        for value in (None, False, '', '0' * 32, 'tab:' + tab, {'id': tab}):
            read(dict(req, tab=value), 'Invalid')
        task = json.loads(self.cli('describe', '--examples', 'task:' + place['task'], '--target', json.dumps(place['target'])))
        for selection, method in [(examples, 'space.list'), (task['examples'], 'run.processes'),
                                  (task['examples'], 'events.subscribe'), (task['examples'], 'pane.split')]:
            read(dict(selection[method]['request'], tab=tab), 'Invalid')
        self.assertEqual((self.cli('journal'), self.cli('list')), before)
        self.cli('park', tab, '2', 'unlimited')
        read(req, 'Stale')
        fresh = dict(requests()['run.processes']['request'], tab=tab, state='parked')
        parked = read(fresh)
        self.assertEqual([r['target']['pane'] for r in parked['results']], [first, split])
        self.assertTrue(all(r['parked'] for r in parked['results']))

    def test_space_examples_observe_only_open_tabs_without_selecting_a_member(self):
        other = self.cli('open', '--', '/bin/cat')
        home = json.loads(self.cli('address', other))['space']
        named = self.cli('space-new', 'Private destination')
        desk = json.loads(self.cli('describe', '--examples'))
        owner = desk['description']['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        args = ('describe', '--examples')
        selector = 'space:' + named

        def check(space, empty, *instance, parked=0):
            layout = json.loads(self.cli('tabs'))['layout']
            sample = json.loads(self.cli(*args, 'space:' + space, *instance))
            expected = dict(space=space, layoutRevision=layout['revision'], empty=empty)
            example = sample['examples'].pop('space.list')
            jobs = sample['examples'].pop('run.processes')
            self.assertEqual(sample, dict(desk, scope=expected))
            self.assertEqual(jobs['request']['scope'], example['request']['scope'])
            command = shlex.split(jobs['command'])
            self.assertEqual(command, ['gentrix', 'processes', '--space', space, '--layout', layout['revision'], *guard])
            direct = json.loads(self.cli(*command[1:]))
            for state in (None, 'open', 'parked'):
                request = dict(jobs['request'], state=state) if state else jobs['request']
                result = json.loads(self.cli('observe', data=json.dumps(request).encode()))
                self.assertEqual((result['space'], result['state'], result['revision']), (space, state, layout['revision']))
                wanted = [t for t in layout['tabs'] if t.get('space', home) == space and
                          (not state or (t['hold'] is not None) == (state == 'parked'))]
                count = sum(1 + len(t['splits']) for t in wanted)
                self.assertEqual((result['eligible'], result['scanned'], result['observed']), (count, count, count))
                self.assertEqual({r['tab'] for r in result['results']}, {t['id'] for t in wanted})
                self.assertNotIn('secret', json.dumps(result))
                if state is None:
                    self.assertEqual([r['target'] for r in result['results']], [r['target'] for r in direct['results']])
            scoped = shlex.split(example['command'])
            self.assertEqual(scoped, ['gentrix', 'spaces', '--explain', space, '--layout', layout['revision'], *guard])
            counts = dict(instance=owner, revision=layout['revision'], space=space, open=int(not empty), parked=parked, ended=0)
            self.assertEqual(json.loads(self.cli(*scoped[1:])), counts)
            self.assertEqual(json.loads(self.cli('spaces', '--explain', space)), counts)
            for name, example in sample['examples'].items():
                program, command, *options = shlex.split(example['command'])
                self.assertEqual(program, 'gentrix')
                if command == 'gents':
                    self.assertEqual(options, [self.gents_reads[name], *guard])
                    continue
                self.assertIn(command, ['describe', 'health', 'storage', 'journal', 'footprint', 'cache', 'pending',
                                        'projects', 'temporary', 'events', 'resources', 'memory', 'pressure', 'build-gate', 'power'])
                flags = {'health': ('--redacted',), 'storage': ('--explain',)}
                expected_flags = {'storage.capacity': ('--capacity',), 'host.components': ('--components',),
                                  'host.capacity': ('--limits',)}.get(name, flags.get(command, ()))
                self.assertEqual(tuple(options), (*expected_flags, *guard))

            return scoped[1:]

        check(home, False)
        read = check(named, True, *guard)
        self.cli(*read[:-1], '7' * 32, failure='Stale')
        self.cli('spaces', '--explain', '7' * 32, failure='Missing')
        for value in ('01', '+1', '-1', str(2**64)):
            self.cli('spaces', '--explain', named, '--layout', value, failure='Gentrix · local runtime')
        pane = self.cli('open', '--space', named, '--purpose', "secret ' ; echo unexpected", '--', '/bin/cat')
        self.assertEqual(json.loads(self.cli(*read, failure='Stale')), {'refused': 'stale'})
        self.cli('split', pane, 'right', '1', '--', '/bin/cat')
        address = json.loads(self.cli('address', pane))
        before = self.events()
        journal = self.cli('journal')
        status = self.status(pane)
        check(named, False, *guard)
        self.cli(*args, selector, '--instance', owner['boot'], '7' * 32, failure='Stale')
        self.cli(*args, 'space:' + 'f' * 32, failure='Stale')
        for invalid in ('space:', 'space:Home', 'space:' + named[:-1], 'space:' + '0' * 32):
            self.cli(*args, invalid, failure='invalid SpaceId')
        pin = ('--target', json.dumps(address['target']))
        for mixed in ((named,), (selector, selector), (selector, *pin),
                      (selector, 'task:' + address['task'], *pin)):
            self.cli(*args, *mixed, failure='Gentrix · local runtime')
        self.assertEqual(self.events('--after', before['resume'])['events'], [])
        self.assertEqual(self.events()['snapshot']['layout'], before['snapshot']['layout'])
        self.assertEqual(self.status(pane), status)
        self.assertEqual(self.cli('journal'), journal)
        self.cli('park', address['tab'], '2', 'unlimited')
        read = check(named, True, parked=1)
        check(home, False, *guard)
        (self.root / 'state/gentrix/layouts').chmod(0o750)
        self.cli('open', failure='StorageBlocked')
        self.assertEqual(json.loads(self.cli(*read))['parked'], 1)
        stop(self.node)
        self.cli(*args, selector, failure='cannot connect')

    def test_bell_marks_observe_parser_effects_without_replay_or_authority(self):
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'\x07\x1b]2;private title\x07ready')
assert os.read(0, 1) == b'a'
os.write(1, b'\x1b]133;A\x07\x1b[?1049h\x1b[Halt')
assert os.read(0, 1) == b'b'
os.write(1, b'\x07\x07')
assert os.read(0, 1) == b'c'
os.write(1, b'\x1b[?1049l\x07')
''')
        self.cli('wait-output', pane, '3', '--screen', 'ready')
        address = json.loads(self.cli('address', pane))
        target = address['target']
        ref = 'task:' + address['task']
        pin = ['--target', json.dumps(target)]
        owner = target['instance']
        guard = [*pin, '--instance', owner['boot'], owner['keeper']]
        command = ['output-cursor', ref, '--bells', *guard]
        initial = self.status(pane)
        cut = json.loads(self.cli(*command))
        mark = cut['resume']
        self.assertEqual(cut, dict(target=target, bells='1', newBells=None, eof=False, resume=mark))
        self.assertTrue(mark.startswith('bells:'))
        raw = json.loads(self.cli('output-cursor', ref))['resume']
        for flag, wrong, reason in [('--after', mark, 'Stale'), ('--after-bell', raw, 'Stale'),
                                    ('--after-bell', mark.replace(pane, 'e'*32), 'Stale'),
                                    ('--after-bell', mark[:-1] + '9', 'Gap')]:
            refused = self.cli('wait-output', '--observe', ref, '0', flag, wrong, *guard, failure=reason)
            self.assertEqual(json.loads(refused), {'refused': reason.lower()})
        request = dict(version=1, capability='output.bells', scope=dict(task=dict(id=address['task'], target=target)))
        def observe(payload, failure=None):
            return json.loads(self.cli('observe', data=json.dumps(payload).encode(), failure=failure))
        self.assertEqual(observe(request), cut)
        after = dict(until='bells', seconds=0, after=mark)
        self.assertEqual(observe(dict(request, capability='output.wait', wait=after), 'Invalid'), {'refused':'invalid'})
        self.assertEqual(observe(dict(request, wait=dict(after, after=raw)), 'Stale'), {'refused':'stale'})
        self.assertEqual(observe(dict(request, wait=after)), dict(cut, until='bells', newBells='0', observed=False, outcome='deadline'))
        self.assertEqual(self.status(pane), initial)
        query = dict(target=target, after={'bells':'1'}, millis=0)
        for name in ('output.wait', 'output.bells'):
            with self.assertRaises(EOFError):
                self.connect([name])(wait_output=query)
        rpc = self.connect(['output.wait', 'output.bells'])
        self.assertEqual(rpc(wait_output=query)['output']['bells'], '1')
        self.assertNotIn('bells', rpc(wait_output=dict(query, after=None))['output'])
        self.assertEqual(rpc(wait_output=dict(query, after={'bells':'2'})), {'refused':'gap'})
        self.cli('resize', pane, '94', '22')
        self.cli('send', pane, data=b'a')
        self.cli('wait-output', pane, '3', '--screen', 'alt')
        self.assertEqual(json.loads(self.cli(*command)), cut)
        self.assertEqual(self.cli('wait-output', pane, '0', '--after-bell', mark, failure='timed out'), '')
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli(*command)), cut)
        watchers = []
        for _ in range(2):
            proc = sp.Popen([BIN / 'gentrix', 'wait-output', '--observe', ref, '4', '--after-bell', mark, *guard],
                            cwd=self.root, env=self.env, stdout=sp.PIPE)
            self.addCleanup(stop, proc)
            watchers.append(proc)
        self.assertFalse(select.select([p.stdout for p in watchers], [], [], .1)[0])
        self.cli('send', pane, data=b'b')
        for proc in watchers:
            result = json.loads(proc.communicate(timeout=3)[0])
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(result['outcome'], 'match')
            self.assertIn(result['newBells'], ('1', '2'))
        self.cli('send', pane, data=b'c')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        final = observe(dict(request, wait=after))
        self.assertEqual((final['bells'], final['newBells'], final['outcome'], final['eof']), ('4', '3', 'match', True))
        quiet = observe(dict(request, wait=dict(after, seconds=3, after=final['resume'])))
        self.assertEqual((quiet['outcome'], quiet['observed'], quiet['newBells']), ('eof', False, '0'))
        self.assertNotIn('private title', str(final))
        self.assertNotIn('bells', str(self.events()))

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
        guard = ['--target', json.dumps(target)]
        for condition in (['--screen', 'ready'], ['--recent', '1', 'ready', '--line'], ['--after', cut['resume']]):
            self.cli('wait-output', task, '0', *condition, '--target', json.dumps(dict(target, occupant='2')), failure='Stale')
        match = json.loads(self.cli('wait-output', task, '0', '--screen', 'ready', *guard))
        self.assertEqual((match['target'], match['existing']), (target, True))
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
        delta = json.loads(self.cli('wait-output', task, '3', '--after', cut['resume'], *guard))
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

    def test_observed_output_separates_deadline_final_match_quiet_eof_and_refusals(self):
        pane = self.cli('open', '--grid', '22x2', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'--instance\r\n--target\r\nsecret-before')
assert os.read(0, 1) == b'a'
os.write(1, b'\r\nsecret-last')
''')
        self.cli('wait-output', pane, '3', '--screen', 'secret-before')
        addr = json.loads(self.cli('address', pane))
        task = 'task:' + addr['task']
        target = addr['target']
        guard = ['--instance', target['instance']['boot'], target['instance']['keeper']]
        pin = ['--target', json.dumps(target), *guard]
        before = self.status(pane)['grants']
        cursor = json.loads(self.cli('output-cursor', task, *pin))
        def check(until, outcome, *condition, seconds='0'):
            result = json.loads(self.cli('wait-output', '--observe', task, seconds, *condition, *pin))
            self.assertEqual((result['target'], result['until'], result['outcome'], result['observed']),
                             (target, until, outcome, outcome == 'match'))
            for secret in ['secret-', 'grants', 'pid', 'writer', 'no-such-text']:
                self.assertNotIn(secret, str(result))
            return result
        mark = cursor['resume']
        now = check('bytes', 'deadline', '--after', mark)
        self.assertEqual((now['resume'], now['newBytes'], now['eof']), (mark, '0', False))
        self.assertTrue(check('screen', 'match', '--screen', 'secret-before', '--line')['existing'])
        self.assertEqual(check('recent', 'deadline', '--recent', '64', 'no-such-text')['historyRows'], 1)
        self.assertTrue(check('recent', 'match', '--recent', '1', '--instance', '--line')['existing'])
        for args in [('--recent', '1', '--instance', '--physical', '--line'), ('--screen', '--target', '--line', '--physical')]:
            result = json.loads(self.cli('wait-output', '--observe', pane, '0', *args))
            self.assertTrue(result['observed'])
        self.assertEqual(check('screen', 'deadline', '--screen', '--instance', '--physical', '--line')['resume'], mark)
        self.assertEqual(check('screen', 'deadline', '--screen', 'no-such-text', seconds='1')['resume'], mark)
        self.assertEqual(self.status(pane)['grants'], before)
        self.cli('resize', pane, '40', '4')
        resized = self.status(pane)['grants']
        self.assertEqual(resized['writer'], before['writer'])
        self.assertEqual(check('bytes', 'deadline', '--after', mark)['parsed'], cursor['parsed'])
        for selector, suffix, reason in [
            ('task:' + 'e'*32, ['--screen', 'secret-before', *guard], 'Missing'),
            (task, ['--screen', 'secret-before', '--target', json.dumps(dict(target, occupant='2')), *guard], 'Stale'),
            (task, ['--after', mark, *guard[:-1], 'd'*32], 'Stale'),
            (task, ['--after', mark.rsplit(':', 1)[0] + ':9999999'], 'Gap'),
            (task, ['--after', mark.replace(pane, 'a'*32)], 'Stale'),
        ]:
            refused = self.cli('wait-output', '--observe', selector, '0', *suffix, failure=reason)
            self.assertEqual(json.loads(refused), {'refused': reason.lower()})
        self.assertEqual(self.status(pane)['grants'], resized)
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.cli('send', pane, data=b'a')
        self.cli('wait', pane, '3')
        final = check('bytes', 'match', '--after', mark)
        self.assertTrue(final['eof'])
        self.assertEqual(int(final['newBytes']), len(b'\r\nsecret-last'))
        self.assertTrue(check('screen', 'match', '--screen', 'secret-last')['existing'])
        self.assertEqual(check('bytes', 'eof', '--after', final['resume'], seconds='3')['newBytes'], '0')
        self.assertEqual(check('screen', 'eof', '--screen', 'no-such-text', seconds='3')['resume'], final['resume'])
        self.assertFalse(check('recent', 'eof', '--recent', '64', 'no-such-text')['existing'])

    def test_private_wait_input_is_bounded_exact_and_never_a_terminal_argument(self):
        pane = self.cli('open', '--grid', '16x2', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'x\r\n' * 18000 + 'private  pattern界\r\n--stdin'.encode())
assert os.read(0, 1) == b'!'
os.write(1, b'\r\nfinished')
''')
        self.cli('wait-output', pane, '5', '--screen', '--stdin')
        before = self.status(pane)
        target = before['target']
        guard = ['--instance', target['instance']['boot'], target['instance']['keeper']]
        pin = ['--target', json.dumps(target), *guard]
        base = ['wait-output', '--observe', pane, '0', '--stdin']
        pattern = 'private  pattern界'.encode()
        def check(*args, data=pattern):
            reply = self.cli(*base, *args, *pin, data=data)
            self.assertNotIn('pattern', reply)
            return json.loads(reply)
        self.assertEqual(check('--screen')['outcome'], 'deadline')
        self.assertEqual(check('--recent', '1', '--physical')['outcome'], 'deadline')
        self.assertEqual(check('--recent', '1', '--line', data=pattern[1:])['outcome'], 'deadline')
        self.assertEqual(check('--recent', '1', data=b'private pattern')['outcome'], 'deadline')
        matched = check('--recent', '1', '--line')
        self.assertTrue(matched['existing'] and matched['historyGap'])
        self.assertEqual(matched['historyRows'], 1)
        self.assertEqual(check('--screen', data=b'x'*4096)['outcome'], 'deadline')
        for args in (['--screen'], ['--recent', '64']):
            cut = json.loads(self.cli(*base, *args, *guard, data=b'--stdin'))
            self.assertTrue(cut['observed'])
        for data, reason in [(b'', '1..4096'), (b'x'*4097, '1..4096'), (b'x\n', '1..4096'),
                             (b'\0', '1..4096'), (b'\xff', 'UTF-8')]:
            self.cli(*base, '--screen', data=data, failure=reason)
        for count in ['0', '65']:
            self.cli(*base, '--recent', count, data=pattern, failure='1..64')
        stale = self.cli(*base, '--screen', '--target', json.dumps(dict(target, occupant='2')), data=b'', failure='Stale')
        self.assertEqual(json.loads(stale), {'refused': 'stale'})
        self.assertEqual(self.status(pane), before)
        waiting = sp.Popen([BIN / 'gentrix', 'wait-output', '--observe', pane, '5', '--stdin', '--screen', '--line', *pin],
                           stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE, env=self.env, cwd=self.root)
        self.addCleanup(stop, waiting)
        waiting.stdin.write(b'finished')
        waiting.stdin.close()
        waiting.stdin = None
        with self.assertRaises(sp.TimeoutExpired):
            waiting.wait(timeout=.2)
        self.assertNotIn('finished', str(waiting.args))
        self.cli('send', pane, data=b'!')
        stdout, stderr = waiting.communicate(timeout=4)
        self.assertEqual(waiting.returncode, 0, stderr)
        self.assertNotIn(b'finished', stdout + stderr)
        self.assertEqual((json.loads(stdout)['outcome'], json.loads(stdout)['existing']), ('match', False))
        self.cli('wait', pane, '3')
        self.assertEqual(check('--screen', data=b'absent')['outcome'], 'eof')
        self.cli('wait-output', pane, '0', '--stdin', '--screen', data=b'absent', failure='end of output')

    def test_output_pin_does_not_consume_literal_option_text(self):
        pane = self.cli('open', '--grid', '20x2', '--', '/bin/printf', '--target\na\nb')
        target = json.loads(self.cli('wait', pane, '3'))['target']
        for suffix in ([], ['--target', json.dumps(target)]):
            page = json.loads(self.cli('wait-output', pane, '0', '--recent', '1', '--target', '--line', *suffix))
            self.assertEqual((page['target'], page['historyRows'], page['existing']), (target, 1, True))
        self.cli('wait-output', pane, '0', '--screen', '--target', '--physical', failure='end of output')

    def test_command_search_never_falls_back_to_a_screen_or_later_frame(self):
        group = self.cli('space-new', 'Marked')
        pane = self.cli('open', '--space', group, '--grid', '12x5', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, ('\x1b]133;A\x07$ \x1b]133;B\x0701234567ABcd 𝄞needle\r\n'
             '\x1b]133;C;cmdline_url=metadata\x07𝄞12345678result-only\r\nnext\r\n\x1b]133;D;0\x07'
             '\x1b]133;A\x07$ \x1b]133;B\x07draft').encode())
assert os.read(0, 1) == b'1'
os.write(1, b'\r\n\x1b]133;C\x07unfinished')
assert os.read(0, 1) == b'2'
os.write(1, b'\x1b]133;D;0\x07\x1b[?1049h\x1b[Halt-only')
os.read(0, 1)
''')
        self.cli('wait-output', pane, '3', '--screen', 'draft')
        unmarked = self.cli('open', '--', '/bin/sh', '-c', 'printf "ABcd 𝄞needle"; exec cat')
        self.cli('wait-output', unmarked, '3', '--screen', 'needle')
        before = self.status(pane)
        target = before['target']
        owner = target['instance']
        pin = ['--instance', owner['boot'], owner['keeper']]
        def scan(text, *args):
            raw = self.cli('search-output', '--command', *args, *pin, data=text.encode())
            for word in ('needle', 'draft', 'result-only', 'metadata'):
                self.assertNotIn(word, raw)
            return json.loads(raw)
        all_ = scan('ABcd')
        self.assertEqual((all_['eligible'], all_['scanned'], all_['missingCommands'], all_['unsupportedCommands']), (2, 1, 1, 0))
        hit, = all_['results']
        self.assertEqual(hit['target'], target)
        self.assertEqual((hit['commandStart'], hit['commandEnd'], hit['frame']), (8, 12, before['frame']))
        self.assertNotIn('start', hit)
        for word in ('draft', 'result-only', 'metadata', 'Needle', 'needle$'):
            self.assertFalse(scan(word)['results'])
        self.assertEqual(scan('needle', '--space', group)['results'][0]['commandStart'], 15)
        read = ['command-at', pane, hit['frame'], '--target', json.dumps(target), *pin]
        self.assertEqual(json.loads(self.cli(*read)), dict(target=target, frame=hit['frame'], command='01234567ABcd 𝄞needle\n'))
        self.cli('command-at', unmarked, *read[2:], failure='Stale')
        self.cli(*read[:-1], 'f' * 32, failure='Stale')
        self.cli(*read[:-3], failure='Gentrix')
        def marked(text, *args):
            raw = self.cli('search-output', '--output', *args, *pin, data=text.encode())
            for word in ('needle', 'draft', 'result-only', 'metadata', 'next', '𝄞'):
                self.assertNotIn(word, raw)
            return json.loads(raw)
        output = marked('result-only')
        self.assertEqual((output['eligible'], output['scanned'], output['missingOutputs'], output['unsupportedOutputs']), (2, 1, 1, 0))
        match, = output['results']
        self.assertEqual(match, {**{key: value for key, value in hit.items() if not key.startswith('command')},
                                 'outputStart': 10, 'outputEnd': 21})
        for word in ('draft', 'needle', 'metadata', 'Result', 'onlynext'):
            self.assertFalse(marked(word)['results'])
        self.assertEqual(marked('next', '--space', group)['results'][0]['outputStart'], 22)
        self.assertEqual(marked('𝄞', '--state', 'open')['results'][0]['outputEnd'], 2)
        for mode, word, expected in [(marked, 'result-only', match), (scan, 'ABcd', hit)]:
            one = mode(word, '--tab', hit['tab'])
            self.assertEqual((one['eligible'], one['scanned'], one['results']), (1, 1, [expected]))
        output_read = ['output-at', *read[1:]]
        self.assertEqual(json.loads(self.cli(*output_read)), dict(target=target, frame=hit['frame'], output='𝄞12345678result-only\nnext\n'))
        self.cli('output-at', unmarked, *read[2:], failure='Stale')
        self.cli(*output_read[:-1], 'f' * 32, failure='Stale')
        self.cli(*output_read[:-3], failure='Gentrix')
        for flags in [('--command', '--recent', '1'), ('--recent', '1', '--command'), ('--command', '--command'),
                      ('--output', '--recent', '1'), ('--recent', '1', '--output'), ('--output', '--output'),
                      ('--command', '--output'), ('--output', '--command')]:
            self.cli('search-output', *flags, data=b'ABcd', failure='Gentrix')
        self.assertEqual(self.status(pane)['grants'], before['grants'])
        self.cli('send', pane, data=b'1')
        self.cli('wait-output', pane, '3', '--screen', 'unfinished')
        self.assertEqual(json.loads(self.cli(*read, failure='Gap')), {'refused': 'gap'})
        self.assertEqual(json.loads(self.cli(*output_read, failure='Gap')), {'refused': 'gap'})
        partial = marked('unfinished', '--space', group)
        self.assertEqual((partial['scanned'], partial['missingOutputs'], partial['results']), (0, 1, []))
        incomplete = scan('draft', '--space', group)
        self.assertEqual((incomplete['scanned'], incomplete['missingCommands'], incomplete['results']), (0, 1, []))
        self.cli('send', pane, data=b'2')
        self.cli('wait-output', pane, '3', '--screen', 'alt-only')
        alternate = marked('alt-only', '--space', group)
        self.assertEqual((alternate['scanned'], alternate['unsupportedOutputs'], alternate['results']), (0, 1, []))
        alt = scan('alt-only', '--space', group)
        self.assertEqual((alt['scanned'], alt['unsupportedCommands'], alt['results']), (0, 1, []))
        self.cli('park', hit['tab'], hit['tabRevision'], 'unlimited')
        self.assertEqual(scan('draft', '--state', 'parked')['eligible'], 1)
        self.assertEqual(scan('draft', '--state', 'open')['eligible'], 1)
        self.cli('search-output', '--command', '--layout', all_['revision'], data=b'x', failure='Stale')

    def test_output_search_limits_disclosure_and_binds_physical_offsets(self):
        group = self.cli('space-new', 'Group')
        pane = self.cli('open', '--space', group, '--grid', '12x3', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, 'old\r\n0123456789ABcd 癒 𝄞needle\r\nhard\r\nbreak'.encode())
assert os.read(0, 1) == b'g'
os.write(1, b'\x1b[?1049h\x1b[Halt-only')
os.read(0, 1)
''')
        self.cli('wait-output', pane, '3', '--screen', 'break')
        def scan(text, *args):
            raw = self.cli('search-output', *args, data=text.encode())
            self.assertNotIn('needle', raw)
            self.assertNotIn('break', raw)
            return json.loads(raw)
        recent = ('--recent', '64')
        before = self.status(pane)
        self.assertFalse(scan('ABcd')['results'])
        self.assertFalse(scan('hardbreak', *recent)['results'])
        self.assertFalse(scan('Needle', *recent)['results'])
        result = scan('ABcd', *recent)
        hit, = result['results']
        self.assertEqual(hit['target'], before['target'])
        self.assertEqual(hit['frame'], before['frame'])
        self.assertEqual(hit['end'], {'row': hit['start']['row'] + 1, 'column': 2})
        self.assertEqual(hit['start']['column'], 10)
        self.assertLess(hit['start']['row'], 0)
        across = scan('𝄞needle', *recent)['results'][0]
        self.assertEqual(across['start']['column'], 5)
        self.assertEqual(scan('needle', *recent)['results'][0]['start']['column'], 7)
        self.assertEqual(scan('AB', *recent)['results'][0]['end']['column'], 12)
        self.assertEqual(scan('cd ', *recent)['results'][0]['start']['column'], 0)
        self.assertFalse(scan('cd  ', *recent)['results'])
        self.assertFalse(scan('old', '--recent', '1')['results'])
        self.assertEqual(self.status(pane)['grants'], before['grants'])
        self.cli('send', pane, data=b'g')
        self.cli('wait-output', pane, '3', '--screen', 'alt-only')
        self.assertFalse(scan('old', *recent)['results'])
        alt = scan('alt-only', *recent)
        self.assertEqual(alt['alternateScreens'], 1)
        self.assertEqual(alt['results'][0]['historyRows'], 0)
        self.assertIsNone(alt['results'][0]['historyGap'])
        for data in (b'', b'line\n', b'\0', b'x' * 4097):
            self.cli('search-output', data=data, failure='1..4096')
        self.cli('search-output', data=b'\xff', failure='UTF-8')
        for n in ('0', '65'):
            self.cli('search-output', '--recent', n, data=b'x', failure='1..64')
        self.cli('search-output', '--space', 'f' * 32, data=b'x', failure='Missing')
        self.cli('search-output', '--state', 'emptied', data=b'x', failure='Gentrix')
        self.cli('search-output', '--space', group, '--space', group, data=b'x', failure='Gentrix')

    def test_search_and_evidence_agree_on_spaces_inside_a_wrapped_line(self):
        pane = self.cli('open', '--grid', '12x4', '--', '/bin/sh', '-c',
                        r'''printf '01234567890 end   \nlast\033[41m   \033[m\nready'; exec cat''')
        self.cli('wait-output', pane, '3', '--screen', 'ready')
        before = self.status(pane)
        task = 'task:' + json.loads(self.cli('address', pane))['task']
        screen = '01234567890 \nend\nlast\nready'
        self.assertEqual(self.cli('capture', pane), screen)
        self.assertEqual(self.cli('capture', task, '--logical'), '01234567890 end\nlast\nready')
        self.assertEqual(json.loads(self.cli('evidence', task))['text'], screen)
        mapped = json.loads(self.cli('evidence', task, '--cells'))
        self.assertEqual(mapped['text'], screen)
        self.assertEqual(mapped['cells'], dict(columns=12, screen=[[]] * 4))
        def search(text):
            return json.loads(self.cli('search-output', data=text.encode()))['results']
        for missing in ('90end', '90  end', 'endlast', 'last ', 'end '):
            self.assertEqual(search(missing), [], missing)
        hit, = search('90 end')
        self.assertEqual(hit['frame'], before['frame'])
        self.assertEqual(hit['start'], dict(row=0, column=9))
        self.assertEqual(hit['end'], dict(row=1, column=3))
        self.assertEqual(search('90 ')[0]['end'], dict(row=0, column=12))
        self.assertEqual(search('end')[0]['start'], dict(row=1, column=0))
        self.cli('wait-output', pane, '0', '--screen', '01234567890 end', '--line')
        self.cli('wait-output', pane, '0', '--screen', '90end', failure='timed out')
        self.assertEqual(self.status(pane)['grants'], before['grants'])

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
        pin = ('--frame', self.status(pane)['frame'], '--target', json.dumps(self.status(pane)['target']))
        self.assertEqual(self.cli('capture', pane, '--recent', '1', *pin), '0123456789AB\ncd\nhard\nbreak')
        self.assertEqual(self.cli('capture', pane, '--recent', '1', '--logical', *pin), '0123456789ABcd\nhard\nbreak')
        self.assertEqual(self.cli('capture', pane, '--recent', '64', '--logical', *pin), 'old\n0123456789ABcd\nhard\nbreak')
        self.assertEqual(self.cli('capture', pane, '--logical', *pin), 'cd\nhard\nbreak')
        self.assertTrue(match('--recent', '1', '0123456789AB', '--line', '--physical')['physical'])
        self.assertEqual(self.status(pane)['grants'], before)
        for n in ('0', '65'):
            self.cli('wait-output', pane, '0', '--recent', n, 'x', failure='1..64')
        for text in ('', 'a\nb', 'a' * 4097):
            self.cli('wait-output', pane, '0', '--screen', text, failure='1..4096')
        self.cli('send', pane, data=b'g')
        self.cli('wait-output', pane, '3', '--screen', 'alt-only')
        self.assertEqual(self.cli('capture', pane, '--recent', '1', '--logical', *pin, failure='Gap'), '')
        self.assertEqual(self.cli('capture', pane, '--recent', '1', failure='alternate screen'), '')
        self.assertEqual(self.cli('capture', pane, '--logical', '--trim-tail'), 'alt-only')
        self.assertEqual(self.cli('capture', pane, '--recent', '1', '--format', 'html', failure='alternate screen'), '')
        self.assertEqual(self.cli('capture', pane, '--trim-tail', '--format', 'ansi'), 'alt-only')
        alt = match('--recent', '64', 'alt-only')
        observed = json.loads(self.cli('wait-output', '--observe', pane, '0', '--recent', '64', 'old'))
        self.assertEqual((observed['observed'], observed['outcome'], observed['alternate'], observed['historyGap']),
                         (False, 'deadline', True, None))
        self.assertTrue(alt['alternate'])
        self.assertIsNone(alt['historyGap'])
        self.assertEqual(alt['historyRows'], 0)
        ref = 'task:' + json.loads(self.cli('address', pane))['task']
        cut = json.loads(self.cli('evidence', ref))
        self.assertEqual(cut['retained'], 0)
        self.assertIn('alt-only', cut['text'])
        self.assertNotIn('old', cut['text'])
        miss('--recent', '64', 'old')
        miss('--recent', '64', 'break')
        self.cli('send', pane, data=b'q')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)

    def test_closing_a_bounded_wait_pipe_cancels_only_its_reader(self):
        pane = self.cli('open', '--operation', OP, '--', '/bin/cat')
        tab = json.loads(self.cli('address', pane))['tab']
        cursor = self.events('--tab', tab)['resume']
        output = json.loads(self.cli('output-cursor', pane))['resume']
        bells = json.loads(self.cli('output-cursor', pane, '--bells'))['resume']
        before = self.status(pane)
        def subscribe(*args):
            proc = sp.Popen([BIN / 'gentrix', *args], env=self.env, cwd=self.root,
                            stdout=sp.PIPE, stderr=sp.DEVNULL)
            self.addCleanup(stop, proc)
            return proc
        live = subscribe('wait-output', pane, '10', '--after', output)
        waits = [subscribe(*args) for args in (
            ('events', '--after', cursor, '--wait', '5000'),
            ('wait-close', '--observe', '--pane', pane, '30'),
            ('wait-close', '--observe', '--pane', 'operation:' + OP, '30', '--instance',
             before['target']['instance']['boot'], before['target']['instance']['keeper']),
            ('wait-close', tab, '30'),
            ('wait', '--observe', pane, '30', '--exit'),
            ('wait', pane, '30'),
            ('wait-output', pane, '30', '--after', output),
            ('wait-output', pane, '30', '--after-bell', bells),
            ('wait-output', pane, '30', '--screen', 'never'),
            ('wait-output', '--observe', pane, '30', '--after', output),
            ('wait-output', '--observe', pane, '30', '--recent', '8', 'never'),
        )]
        typed = sp.Popen([BIN / 'gentrix', 'observe'], env=self.env, cwd=self.root,
                         stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL)
        self.addCleanup(stop, typed)
        typed.stdin.write(json.dumps(dict(version=1, capability='events.subscribe',
                                          scope=dict(tab=dict(instance=before['target']['instance'], id=tab)),
                                          page=dict(after=cursor, waitMs=5000))).encode())
        typed.stdin.close()
        waits.append(typed)
        self.assertFalse(select.select([p.stdout for p in [*waits, live]], [], [], .2)[0])
        for proc in waits:
            proc.stdout.close()
        for proc in waits:
            self.assertNotEqual(proc.wait(timeout=2), 0)
        self.assertIsNone(live.poll())
        self.assertEqual(self.status(pane), before)
        self.cli('send', pane, data=b'still here\n')
        out, _ = live.communicate(timeout=3)
        self.assertEqual(live.returncode, 0)
        self.assertGreater(int(json.loads(out)['newBytes']), 0)
        self.assertIn('still here', self.cli('capture', pane))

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
        observed = sp.Popen([BIN / 'gentrix', 'wait-output', '--observe', pane, '30', '--after', cursor],
                            env=self.env, cwd=self.root, stdout=sp.PIPE, stderr=sp.PIPE)
        self.addCleanup(stop, observed)
        with self.assertRaises(sp.TimeoutExpired):
            observed.wait(timeout=.2)
        stop(self.node)
        lost, _ = observed.communicate(timeout=3)
        self.assertNotEqual(observed.returncode, 0)
        self.assertEqual(lost, b'')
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

    def test_starting_directory_requires_its_capability_and_a_live_pin(self):
        layout = json.loads(self.cli('tabs'))['layout']
        launch = dict(operation=OP, instance=layout['instance'], program='/bin/sh', args=[],
                      cwd=str(self.root), size=dict(cols=80, rows=24))
        wrong = dict(device='1', inode='2', createdSecs='3', createdNanos=0)
        request = dict(launch=launch, origin='initial', space=layout['space'], layout=layout['revision'],
                       project=None, placement=None, directory=wrong)
        methods = ['space.initialize', 'operation.finish', 'shell.directory']
        for missing in methods:
            rpc = self.connect([m for m in methods if m != missing])
            with self.assertRaises(EOFError):
                rpc(allocation=dict(request=request, check=False))
            self.cli('inspect', OP, failure='Missing')
        rpc = self.connect(methods)
        self.assertEqual(rpc(allocation=dict(request=request, check=True)), {'refused': 'stale'})
        self.cli('inspect', OP, failure='Missing')
        self.assertEqual(rpc(allocation=dict(request=request, check=False)), {'refused': 'launch_failed'})
        self.assertEqual(json.loads(self.cli('list')), [])
        self.cli('inspect', OP, failure='LaunchFailed')

        self.cli('open', '--', '/bin/cat')
        live = json.loads(self.cli('tabs'))['layout']
        tab, = live['tabs']
        split = dict(tab=tab['id'], expected=tab['revision'], anchor=tab['root'], side='above')
        operation = '3' * 32
        request.update(placement=split, layout=live['revision'], origin='manual',
                       launch=dict(launch, operation=operation))
        methods = ['operation.finish', 'shell.directory', 'pane.split', 'shell.split_directory']
        for missing in methods:
            rpc = self.connect([m for m in methods if m != missing])
            with self.assertRaises(EOFError):
                rpc(allocation=dict(request=request, check=False))
        self.cli('inspect', operation, failure='Missing')
        rpc = self.connect(methods)
        self.assertEqual(rpc(allocation=dict(request=request, check=True)), {'refused': 'stale'})
        self.cli('inspect', operation, failure='Missing')
        self.assertEqual(rpc(allocation=dict(request=request, check=False)), {'refused': 'launch_failed'})
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], live)

    def test_program_tab_needs_the_installed_client_and_all_launch_authorities(self):
        layout = json.loads(self.cli('tabs'))['layout']
        launch = dict(operation=OP, instance=layout['instance'], program='/bin/true', args=[],
                      cwd=str(self.root), size=dict(cols=80, rows=24))
        request = dict(launch=launch, space=layout['space'], layout=layout['revision'], executable='sha256:' + 'a' * 64,
                       directory=dict(device='1', inode='2', createdSecs='3', createdNanos=0))
        methods = ['program.tab', 'space.open', 'shell.directory']
        for missing in methods:
            with self.assertRaises(EOFError):
                self.connect([m for m in methods if m != missing])(program_tab=request)
        self.assertEqual(self.connect(methods)(program_tab=request), {'refused': 'denied'})
        self.cli('inspect', OP, failure='Missing')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)

    def test_program_split_needs_the_installed_client_and_all_launch_authorities(self):
        self.cli('open', '--', '/bin/cat')
        layout = json.loads(self.cli('tabs'))['layout']
        tab, = layout['tabs']
        launch = dict(operation=OP, instance=layout['instance'], program='/bin/true', args=[],
                      cwd=str(self.root), size=dict(cols=80, rows=24))
        directory = dict(device='1', inode='2', createdSecs='3', createdNanos=0)
        placement = dict(tab=tab['id'], expected=tab['revision'], anchor=tab['root'], side='right')
        request = dict(launch=launch, space=layout['space'], layout=layout['revision'], executable='sha256:' + 'a' * 64,
                       directory=directory, placement=placement)
        methods = ['program.split', 'program.tab', 'space.open', 'shell.directory', 'pane.split']
        project = dict(id='2' * 32, root=launch['cwd'], identity=directory)
        for binding, required in [(None, methods), (project, methods + ['project.open'])]:
            split = dict(request, project=binding)
            for missing in required:
                with self.assertRaises(EOFError):
                    self.connect([m for m in required if m != missing])(program_split=split)
            self.assertEqual(self.connect(required)(program_split=split), {'refused': 'denied'})
        for invalid in [dict(request, placement=None), dict(request, check=True)]:
            with self.assertRaises(EOFError):
                self.connect(methods)(program_split=invalid)
        self.cli('inspect', OP, failure='Missing')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], layout)

    def test_scratch_launch_cannot_shed_directory_or_manual_open_authority(self):
        layout = json.loads(self.cli('tabs'))['layout']
        launch = dict(operation=OP, instance=layout['instance'], program='/bin/sh', args=[],
                      cwd=str(self.root), size=dict(cols=80, rows=24))
        request = dict(launch=launch, origin='manual', space=layout['space'], layout=layout['revision'],
                       directory=dict(device='1', inode='2', createdSecs='3', createdNanos=0), scratch='4' * 32)
        methods = ['space.open', 'operation.finish', 'shell.directory', 'shell.scratch']
        for missing in methods:
            rpc = self.connect([m for m in methods if m != missing])
            with self.assertRaises(EOFError):
                rpc(allocation=dict(request=request, check=False))
        rpc = self.connect(methods + ['space.initialize'])
        for invalid in [dict(request, origin='initial'), dict(request, directory=None)]:
            self.assertEqual(rpc(allocation=dict(request=invalid, check=False)), {'refused': 'invalid'})
        self.assertEqual(rpc(allocation=dict(request=request, check=True)), {'refused': 'stale'})
        self.cli('inspect', OP, failure='Missing')
        self.assertEqual(self.cli('list'), '[]')

    def test_managed_directory_cannot_drop_placement_or_budget_authority(self):
        desk = json.loads(self.cli('tabs'))['layout']
        launch = dict(operation=OP, instance=desk['instance'], program='/bin/sh', args=[],
                      cwd=str(self.root), size=dict(cols=80, rows=24))
        budget = dict(high=str(32 << 20), max=str(64 << 20), swap='0')
        pin = dict(device='1', inode='2', createdSecs='3', createdNanos=0)
        request = dict(launch=launch, origin='manual', space=desk['space'], layout=desk['revision'],
                       project=None, placement=None, directory=pin, budget=budget)
        methods = ['operation.finish', 'space.open', 'shell.directory', 'run.managed', 'shell.managed']
        for missing in methods:
            for check in (True, False):
                rpc = self.connect([m for m in methods if m != missing])
                with self.assertRaises(EOFError):
                    rpc(allocation=dict(request=request, check=check))
        rpc = self.connect(methods + ['space.initialize'])
        for bad in [dict(request, directory=None), dict(request, origin='initial'),
                    dict(request, budget=dict(budget, max=budget['high'])), dict(request, budget=dict(budget, swap='1'))]:
            for check in (True, False):
                self.assertEqual(rpc(allocation=dict(request=bad, check=check)), {'refused': 'invalid'})
        self.assertEqual(rpc(allocation=dict(request=request, check=True)), {'refused': 'stale'})
        self.cli('inspect', OP, failure='Missing')
        self.assertEqual(rpc(allocation=dict(request=request, check=False)), {'refused': 'launch_failed'})
        for altered in [dict(request, budget=None), dict(request, budget=dict(budget, high=str(31 << 20)))]:
            self.assertEqual(rpc(allocation=dict(request=altered, check=False)), {'refused': 'conflict'})
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], desk)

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

    def test_task_reference_summary_needs_its_own_capability_and_the_original_occupant(self):
        first = self.cli('open', '--purpose', 'private-purpose', '--', '/bin/cat')
        second = self.cli('open', '--', '/bin/true')
        self.cli('wait', second, '3')
        a, b = [json.loads(self.cli('address', pane)) for pane in (first, second)]
        def args(value):
            return 'task-references', 'task:' + value['task'], '--target', json.dumps(value['target'])
        query = dict(task_references=dict(task=a['task'], target=a['target']))
        with self.assertRaises(EOFError):
            self.connect(['task.resolve', 'layout.references'])(**query)
        self.assertEqual(self.connect(['task.references'])(**query), {'refused': 'denied'})
        for address in (a, b):
            self.assertEqual(json.loads(self.cli(*args(address))), dict(task=address['task'], target=address['target'],
                             references=dict(gents='missing', folder='missing')))
        self.cli(*args(dict(a, target=b['target'])), failure='Stale')
        self.cli(*args(dict(a, target=dict(a['target'], occupant='2'))), failure='Stale')
        self.cli(*args(dict(a, target=dict(a['target'], instance=dict(a['target']['instance'], keeper='e' * 32)))), failure='Stale')
        self.cli('task-references', first, '--target', json.dumps(a['target']), failure='Gentrix')

    def test_personal_list_undo_does_not_retarget_a_replacement_keeper(self):
        def completed():
            pane = self.cli('open', '--', '/bin/true')
            self.cli('wait', pane, '3')
            return json.loads(self.cli('address', pane))

        old = completed()
        owner = old['target']['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        change = dict(task=old['task'], target=old['target'], state='archived')
        record = json.loads(self.cli('task-state', 'none', *guard, data=json.dumps(change).encode()))
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        new = completed()
        self.assertNotEqual(owner, new['target']['instance'])
        current = self.events('--personal')['disposition']
        self.assertEqual(current, dict(revision=record['revision'], v1={}))
        inverse = dict(change, state=record['previous'])
        self.cli('task-state', record['revision'], *guard, data=json.dumps(inverse).encode(), failure='Stale')
        self.assertEqual(self.events('--personal')['disposition'], current)
        self.assertEqual(json.loads(self.cli('address', new['target']['pane'])), new)

    def test_manual_task_lists_are_private_reversible_and_pinned_to_the_exact_finished_run(self):
        live = self.cli('open', '--', '/bin/cat')
        pane = self.cli('open', '--', '/bin/sh', '-c', 'echo retained; exit 17')
        self.cli('wait', pane, '3')
        original = json.loads(self.cli('address', pane))
        active = json.loads(self.cli('address', live))
        target, task = original['target'], original['task']
        owner = target['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        def read():
            return self.events('--personal', *guard)['disposition']
        def change(rev, state, failure=None, task=task, target=target):
            data = json.dumps(dict(task=task, target=target, state=state)).encode()
            return json.loads(self.cli('task-state', rev, *guard, data=data, failure=failure))
        before = self.events()
        status = self.status(pane)
        self.assertNotIn('disposition', before)
        self.assertEqual(read(), dict(revision=None, v1={}))
        change('none', 'archived', 'Denied', active['task'], active['target'])
        change('none', 'settled', 'Stale', active['task'])
        change('none', 'settled', 'Stale', target=dict(target, occupant='3'))
        change('none', 'finished', 'Invalid')
        settled = change('none', 'settled')
        self.assertEqual(settled['previous'], 'active')
        change('none', 'archived', 'Stale')
        self.assertEqual(read(), dict(revision=settled['revision'], v1={task: dict(target=target, state='settled')}))
        self.assertEqual(self.events(), before)
        self.assertEqual(self.status(pane), status)
        other = self.cli('space-new', 'Other')
        layout = self.events()['snapshot']['layout']
        self.cli('move', original['tab'], '1', original['space'], other, layout['revision'])
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(read()['v1'][task], dict(target=target, state='settled'))
        archived = change(settled['revision'], 'archived')
        self.assertEqual(archived['previous'], 'settled')
        self.assertEqual(read()['v1'][task]['state'], 'archived')
        self.assertEqual(self.cli('capture', pane), 'retained')
        self.assertEqual(self.status(pane), status)
        self.assertEqual(change(archived['revision'], 'archived')['revision'], archived['revision'])
        restored = change(archived['revision'], 'active')
        self.assertEqual(read(), dict(revision=restored['revision'], v1={}))
        change('none', 'settled', 'Stale')
        file = self.root / 'state/gentrix-desktop/task-disposition'
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        lock = os.open(file.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIsNone(read())
            change(restored['revision'], 'settled', 'Busy')
        finally:
            os.close(lock)
        raw = file.read_bytes()[:-1]
        file.write_bytes(raw)
        self.assertIsNone(read())
        change(restored['revision'], 'archived', 'StorageBlocked')
        self.assertEqual(file.read_bytes(), raw)
        self.assertEqual(self.status(pane), status)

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
        explained = self.events('--after', snap['resume'], '--explain')
        self.assertEqual(explained['events'], events)
        self.assertEqual(explained['resume'], changes['resume'])
        descriptions = explained['explanations']
        self.assertEqual([row['sequence'] for row in descriptions], ['1', '2', '3'])
        self.assertIn(pane, descriptions[0]['scope'])
        self.assertIn('Exited (23)', descriptions[-1]['scope'])
        self.assertIn('Output drained', descriptions[-1]['scope'])
        self.assertIsNone(descriptions[-1]['inspect'])
        self.assertNotIn('receipt', descriptions[-1])
        self.assertEqual(json.loads(self.cli(*descriptions[0]['inspect'].split()[1:])), {'opened': final['target']})
        for private in ('hidden-line', 'private', 'grants', 'owner', '/bin/sh', str(self.root)):
            self.assertNotIn(private, str(explained))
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
        lost = self.cli('events', '--after', changes['resume'], '--explain', failure='Stale')
        self.assertEqual(json.loads(lost), {'refused': 'stale'})
        owner = final['target']['instance']
        for command, key in [('wait', pane), ('wait-close', tab)]:
            stale = self.cli(command, '--observe', key, '0', '--instance', owner['boot'], keeper, failure='Stale')
            self.assertEqual(json.loads(stale), {'refused': 'stale'})
        self.assertEqual(self.events()['snapshot']['programs'], [])

    def test_gents_reads_require_a_negotiated_installed_client(self):
        with self.assertRaises(EOFError):
            self.connect(['gents.runtime'])(gents_adapter={})
        with self.assertRaises(EOFError):
            self.connect(['gents.adapter'])(gents_runtime={})
        self.assertEqual(self.connect(['gents.adapter'])(gents_adapter={}), {'refused': 'denied'})
        with self.assertRaises(EOFError):
            self.connect(['gents.read'])(gents_runtime={})
        with self.assertRaises(EOFError):
            self.connect(['gents.runtime'])(gents_list={})
        self.assertEqual(self.connect(['gents.runtime'])(gents_runtime={}), {'refused': 'denied'})
        with self.assertRaises(EOFError):
            self.connect(['run.inspect'])(gents_list={})
        self.assertEqual(self.connect(['gents.read'])(gents_list={}), {'refused': 'denied'})
        scope = dict(installation='local', nodeDid='n', agentDid='a', requesterDid='r', sessionId='id', createdAt='t')
        continuation = dict(gents_continuation=scope)
        with self.assertRaises(EOFError):
            self.connect(['gents.runtime', 'gents.read', 'gents.adapter'])(**continuation)
        self.assertEqual(self.connect(['gents.continuation'])(**continuation), {'refused': 'denied'})
        with self.assertRaises(EOFError):
            self.connect(['gents.continuation'])(gents_list={})
        command = dict(gents_requests=dict(scope=scope, limit=1))
        with self.assertRaises(EOFError):
            self.connect(['gents.read'])(**command)
        self.assertEqual(self.connect(['gents.requests'])(**command), {'refused': 'denied'})
        updates = dict(gents_requests=dict(scope=scope, limit=1, updates=True))
        with self.assertRaises(EOFError):
            self.connect(['gents.requests', 'gents.read'])(**updates)
        self.assertEqual(self.connect(['gents.updates'])(**updates), {'refused': 'denied'})
        message = dict(gents_message=dict(scope=scope, requestId='id', createdAt='t'))
        pin = dict(gents_request_check=dict(message['gents_message'], documentId='doc'))
        with self.assertRaises(EOFError):
            self.connect(['gents.updates', 'gents.link_check', 'gents.message'])(**pin)
        self.assertEqual(self.connect(['gents.request_check'])(**pin), {'refused': 'denied'})
        with self.assertRaises(EOFError):
            self.connect(['gents.request_check'])(**message)
        with self.assertRaises(EOFError):
            self.connect(['gents.read', 'gents.requests'])(**message)
        self.assertEqual(self.connect(['gents.message'])(**message), {'refused': 'denied'})
        with self.assertRaises(EOFError):
            self.connect(['gents.message', 'gents.requests'])(gents_reply=message['gents_message'])
        self.assertEqual(self.connect(['gents.reply'])(gents_reply=message['gents_message']), {'refused': 'denied'})
        with self.assertRaises(EOFError):
            self.connect(['gents.reply', 'gents.requests'])(gents_usage=message['gents_message'])
        self.assertEqual(self.connect(['gents.usage'])(gents_usage=message['gents_message']), {'refused': 'denied'})
        with self.assertRaises(EOFError):
            self.connect(['gents.usage', 'gents.requests'])(gents_tools=message['gents_message'])
        self.assertEqual(self.connect(['gents.tools'])(gents_tools=message['gents_message']), {'refused': 'denied'})
        with self.assertRaises(EOFError):
            self.connect(['gents.read', 'gents.requests'])(gents_queue=scope)
        self.assertEqual(self.connect(['gents.queue'])(gents_queue=scope), {'refused': 'denied'})
        with self.assertRaises(EOFError):
            self.connect(['gents.read'])(gents_questions=scope)
        self.assertEqual(self.connect(['gents.questions'])(gents_questions=scope), {'refused': 'denied'})
        with self.assertRaises(EOFError):
            self.connect(['gents.questions', 'gents.read'])(gents_inbox={})
        self.assertEqual(self.connect(['gents.inbox'])(gents_inbox={}), {'refused': 'denied'})
        question = dict(gents_question=dict(scope=scope, documentId='id', updatedAt='t'))
        with self.assertRaises(EOFError):
            self.connect(['gents.read', 'gents.questions', 'gents.message'])(**question)
        self.assertEqual(self.connect(['gents.question'])(**question), {'refused': 'denied'})
        state = dict(gents_question_state=dict(scope=scope, sourceHash='sha256:' + 'a' * 64,
                     item=dict(documentId='id', requestId='request', createdAt='t', updatedAt='t', deadlineAt=None)))
        with self.assertRaises(EOFError):
            self.connect(['gents.question', 'gents.questions', 'gents.requests'])(**state)
        self.assertEqual(self.connect(['gents.question_state'])(**state), {'refused': 'denied'})
        origin = dict(gents_origin=dict(scope=scope, item=state['gents_question_state']['item']))
        with self.assertRaises(EOFError):
            self.connect(['gents.link', 'gents.inbox', 'gents.updates'])(**origin)
        self.assertEqual(self.connect(['gents.origin'])(**origin), {'refused': 'denied'})
        with self.assertRaises(EOFError):
            self.connect(['gents.link', 'gents.origin', 'gents.read'])(gents_session_links=scope)
        self.assertEqual(self.connect(['gents.session_links'])(gents_session_links=scope), {'refused': 'denied'})
        instance = json.loads(self.cli('describe'))['instance']
        move = dict(request=dict(instance=instance, operation=OP, queue=dict(scope=scope, entries=[]),
                                 source='first', destination='second'), check=False)
        with self.assertRaises(EOFError):
            self.connect(['gents.queue'])(gents_reorder=move)
        self.assertEqual(self.connect(['gents.reorder'])(gents_reorder=move), {'refused': 'denied'})
        self.cli('inspect', OP, failure='Missing')

    def test_reporter_negotiation_never_allows_a_peer_to_supply_a_foreground_pid(self):
        pane = self.cli('open', '--', '/bin/cat')
        original = self.status(pane)
        target = original['target']
        update = dict(target=target, source=None, after='0', change=dict(status=dict(app='claimed', state='working')))
        submit = dict(pid=original['pid'], update=update)
        with self.assertRaises(EOFError):
            self.connect(['program.reports', 'program.timeline', 'program.reporter'])(report=submit)
        with self.assertRaises(EOFError):
            self.connect(['program.report'])(reporter=dict(target=target))
        self.assertEqual(self.connect(['program.report'])(report=submit), {'refused':'denied'})
        peer = self.connect(['program.reporter'])
        self.assertEqual(peer(reporter=dict(target=dict(target, occupant='9'))), {'refused':'stale'})
        sample = peer(reporter=dict(target=target))['reporter']
        self.assertEqual((sample['active'], sample['events'], sample['sequence']), (None, [], '0'))
        self.assertEqual(json.loads(self.cli('reports', pane, '--reporter')), sample)
        self.assertEqual(self.status(pane), original)

    def _status_feed(self, program):
        # The executable name, not an argv alias or the original shell, is the hint.
        shutil.copy('/bin/cat', self.root / program)
        path = self.root / 'private-feed'
        os.mkfifo(path)
        feed = path.open('r+b', buffering=0)
        self.addCleanup(feed.close)
        return feed

    def _display(self, pane, feed, text, tag):
        # A unique marker above the sample acknowledges parsing of the entire update.
        marker = 'private-' + tag
        feed.write((text + '\x1b[1;1H' + marker).encode())
        self.cli('wait-output', pane, '3', '--screen', marker)

    def _explain(self, pane, *flags):
        raw = self.cli('reports', pane, '--explain', *flags)
        self.assertNotIn('private-', raw)
        self.assertNotIn(str(self.root), raw)
        return json.loads(raw)

    @staticmethod
    def _hint(status, program=None, first=None, last=None, rule=None, row=None):
        return dict(status=status, program=program, firstRow=first, lastRow=last, rule=rule, row=row, version=1)

    def test_program_evidence_separates_screen_authority_and_never_creates_requests_or_receipts(self):
        feed = self._status_feed('codex')
        pane = self.cli('open', '--operation', OP, '--grid', '80x12', '--purpose', 'private-task',
                        '--', self.root / 'codex', 'private-feed')
        other = self.cli('open', '--', '/bin/cat')
        self._display(pane, feed, '\x1b[12;1HPress enter to confirm or esc to cancel', 'ready')
        address = json.loads(self.cli('address', pane))
        target = address['target']
        task = 'task:' + address['task']
        owner = target['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        pin = ('--target', json.dumps(target))
        stale = dict(target, occupant='2')
        original = self.status(pane)

        def observations():
            return (self.status(pane), self.events(), self.cli('journal'), self.cli('receipt', OP, *guard),
                    self.cli('reports', pane), self.cli('reports', pane, '--reporter'), self.cli('reports', pane, '--timeline'),
                    self.cli('task-references', task, *pin), self.cli('capture', pane))

        before = observations()
        claims = dict(target=target, frame=original['frame'], exit=None, eof=False, foreground=original['foreground'],
                      reporter=None, sessionClaim=False, root=None, lastChange=None, workingHelpers=0, blockedHelpers=0,
                      evicted=False, source='unknown', state=None, screen=self._hint('not_requested'))
        hint = dict(claims, source='screen', state='blocked',
                    screen=self._hint('matched', 'codex', 5, 12, 'confirmation', 12))
        self.assertEqual(self._explain(pane), claims)
        self.assertEqual(self._explain(task, '--screen', *pin, *guard), hint)
        self.assertEqual(self._explain(task, *pin, *guard), claims)
        for screen, capability, result in [(False, 'program.evidence', claims), (True, 'program.screen_hint', hint)]:
            rpc = self.connect([capability])
            self.assertEqual(rpc(program_evidence=dict(target=target, screen=screen)), {'program_evidence': result})
            self.assertEqual(rpc(program_evidence=dict(target=stale, screen=screen)), {'refused': 'stale'})
            with self.assertRaises(EOFError):
                rpc(program_evidence=dict(target=target, screen=not screen))
            with self.assertRaises(EOFError):
                self.connect([capability])(capture=dict(target=target))
            with self.assertRaises(EOFError):
                self.connect(['program.timeline', 'program.reports', 'program.reporter', 'pane.capture'])(
                    program_evidence=dict(target=target, screen=screen))
        for args in [(other, *pin), (task, '--target', json.dumps(stale)), (task, *pin, *guard[:-1], '7' * 32)]:
            self.cli('reports', args[0], '--explain', '--screen', *args[1:], failure='Stale')
        for flags in [('--screen',), ('--reporter', '--screen'), ('--timeline', '--explain'),
                      ('--explain', '--screen', '--screen')]:
            self.cli('reports', pane, *flags, failure='Gentrix')
        self.assertEqual(observations(), before)
        self.assertEqual(self._completed()['runs'], [])
        self.assertEqual(json.loads(self.cli('search-blocked', '--open'))['results'], [])
        self.assertEqual(json.loads(self.cli('gents', 'inbox', failure='NotConfigured')), {'refused': 'not_configured'})

    def test_program_evidence_matches_only_whole_current_rows_at_the_live_bottom(self):
        feed = self._status_feed('codex')
        pane = self.cli('open', '--grid', '80x12', '--', self.root / 'codex', 'private-feed')
        confirm = 'ENTER to confirm · Esc to cancel'
        timer = '• Working (3s • esc to interrupt)'

        def check(tag, text, state=None, rule=None, row=None):
            self._display(pane, feed, '\x1b[2J' + text, tag)
            sample = self._explain(pane, '--screen')
            self.assertEqual((sample['source'], sample['state']), ('screen' if state else 'unknown', state), tag)
            self.assertEqual(sample['screen'], self._hint('matched' if state else 'no_match', 'codex', 5, 12, rule, row), tag)

        check('past', '\x1b[12;1H' + confirm + '\n' * 12)
        self.assertIn(confirm, self.cli('capture', pane, '--recent', '1'))
        self.assertNotIn(confirm, self.cli('capture', pane))
        check('above', '\x1b[4;1H' + confirm)
        check('edge', '\x1b[5;1H' + confirm, 'blocked', 'confirmation', 5)
        check('timer', '\x1b[10;1H' + timer, 'working', 'interrupt', 10)
        for tag, text in [('reply', timer + '\nprivate-response'), ('prompt', timer + '\n>'),
                          ('spinner', '⠋'), ('generic', 'Allow this action? [y/N]'),
                          ('quoted', 'private-quote: ' + confirm), ('suffix', confirm + ' here'),
                          ('wrapped', 'x' * 80 + confirm), ('split', 'x' * 60 + timer)]:
            check(tag, '\x1b[9;1H' + text)
        self.assertEqual(self._explain(pane)['screen'], self._hint('not_requested'))

    def test_program_evidence_prefers_current_osc_over_spinners_not_retained_results_or_helpers(self):
        feed = self._status_feed('claude-code')
        pane = self.cli('open', '--grid', '80x12', '--', self.root / 'claude-code', 'private-feed')
        timer = '\x1b[11;1H• Working (3s • esc to interrupt)'
        helpers = ('\x1b]7501;state=working:id=private-worker\x07'
                   '\x1b]7501;state=blocked:id=private-worker/sub:kind=permission:msg=U2VjcmV0\x07')
        self._display(pane, feed, timer + helpers, 'helpers')
        plain = self._explain(pane)
        self.assertEqual((plain['source'], plain['state'], plain['workingHelpers'], plain['blockedHelpers']),
                         ('unknown', None, 1, 1))
        sample = self._explain(pane, '--screen')
        match = self._hint('matched', 'claude-code', 5, 12, 'interrupt', 11)
        self.assertEqual(sample, dict(plain, source='screen', state='working', screen=match))

        for state in ('idle', 'working', 'done'):
            self._display(pane, feed, f'\x1b]7501;state={state}:app=private-app:msg=U2VjcmV0\x07', state)
            sample = self._explain(pane, '--screen')
            self.assertEqual(sample, dict(plain, frame=self.status(pane)['frame'], root=state, lastChange=state,
                                          source='osc', state=state, screen=self._hint('reported')))
        self.assertNotIn('Secret', json.dumps(sample))
        self._display(pane, feed, '\x1b]133;A\x07', 'prompt')
        self.assertIn('done', [r['state'] for r in json.loads(self.cli('reports', pane))['osc7501']])
        released = self._explain(pane)
        self.assertEqual((released['root'], released['lastChange'], released['source'], released['state']),
                         (None, 'prompt', 'unknown', None))
        self.assertEqual(self._explain(pane, '--screen'), dict(released, screen=self._hint('released')))
        self._display(pane, feed, '\x1b]7501;state=working\x07\x1b]7501;state=clear\x07', 'clear')
        cleared = self._explain(pane, '--screen')
        self.assertEqual((cleared['lastChange'], cleared['state'], cleared['screen']),
                         ('clear', None, self._hint('released')))

        # Displacing a current root from the record table does not end its timeline.
        flood = ''.join(f'\x1b]7501;state=done:id=private-{i}\x07' for i in range(64))
        self._display(pane, feed, '\x1b]7501;state=idle\x07' + flood, 'displaced')
        self.assertFalse(any(not r['id'] for r in json.loads(self.cli('reports', pane))['osc7501']))
        sample = self._explain(pane, '--screen')
        self.assertEqual((sample['source'], sample['state'], sample['root'], sample['evicted'], sample['screen']),
                         ('osc', 'idle', 'idle', True, self._hint('reported')))
        feed.close()
        self.cli('wait', pane, '3')
        ended = self._explain(pane, '--screen')
        self.assertEqual((ended['source'], ended['state'], ended['exit'], ended['eof'], ended['screen']),
                         ('ended', None, 0, True, self._hint('ended')))

    def test_program_evidence_rejects_argv_aliases_and_ambiguous_foreground_pipelines(self):
        prompt = 'Press enter to confirm or esc to cancel'
        alias = self.cli('open', '--grid', '80x6', '--', '/bin/bash', '-c',
                         r'''stty -echo; printf '\033]2;claude\007ready\n'; exec -a codex /bin/cat''')
        self.cli('wait-output', alias, '3', '--screen', 'ready')
        self.cli('send', alias, data=(prompt + '\n').encode())
        self.cli('wait-output', alias, '3', '--screen', prompt)
        feed = self._status_feed('codex')
        pipeline = self.cli('open', '--grid', '80x6', '--', '/bin/sh', '-i', '-c',
                            './codex private-feed | ./codex; exit $?')
        self._display(pipeline, feed, '\x1b[6;1H' + prompt, 'pipeline')
        for pane, status in [(alias, 'unrecognized'), (pipeline, 'ambiguous')]:
            sample = self._explain(pane, '--screen')
            self.assertEqual((sample['source'], sample['state'], sample['screen']),
                             ('unknown', None, self._hint(status)))

    def test_program_evidence_releases_reporter_on_handoff_and_skips_suspended_foreground_child(self):
        feed = self._status_feed('claude')
        pane = self.cli('open', '--grid', '80x6', '--', '/usr/bin/python3', '-c', r'''
import json, os, signal, subprocess, sys, tty
tty.setraw(0)
cli = [sys.argv[1], 'report']
head = json.loads(subprocess.check_output([*cli, '--caller']))
def submit(**change):
    global head
    body = dict(target=head['target'], source=head.get('source'), after=head['sequence'], change=change)
    head = json.loads(subprocess.check_output([*cli, '--stdin'], input=json.dumps(body).encode()))
submit(session=dict(adapter='gents', sessionId='private-session'))
os.write(1, b'identity-only')
os.read(0, 1)
submit(status=dict(app='private-app', state='idle', title='private-title', message='private-message'))
os.write(1, b'\x1b]7501;state=blocked:kind=permission\x07reported')
os.read(0, 1)
child = os.fork()
if child:
    os.waitpid(child, 0)
    os._exit(0)
os.setpgrp()
signal.signal(signal.SIGTTOU, signal.SIG_IGN)
os.tcsetpgrp(0, os.getpgrp())
os.execl('./claude', 'private-name', 'private-feed')
''', BIN / 'gentrix')
        self.cli('wait-output', pane, '3', '--screen', 'identity-only')
        first = self._explain(pane, '--screen')
        self.assertEqual((first['sessionClaim'], first['reporter'], first['source'], first['state'], first['screen']),
                         (True, None, 'unknown', None, self._hint('unrecognized')))
        self.cli('send', pane, data=b'a')
        self.cli('wait-output', pane, '3', '--screen', 'reported')
        current = self._explain(pane, '--screen')
        self.assertEqual((current['sessionClaim'], current['reporter'], current['root'], current['source'],
                          current['state'], current['screen']), (True, 'idle', 'blocked', 'reporter', 'idle', self._hint('reported')))
        self.cli('send', pane, data=b'b')
        self._display(pane, feed, '\x1b[6;1HEnter to confirm · Esc to cancel', 'handoff')
        live = self._explain(pane, '--screen')
        self.assertEqual((live['sessionClaim'], live['reporter'], live['root'], live['lastChange']),
                         (False, None, None, 'foreground'))
        self.assertEqual((live['source'], live['state'], live['screen']),
                         ('screen', 'blocked', self._hint('matched', 'claude', 1, 6, 'confirmation', 6)))
        pid = live['foreground']
        self.assertNotEqual(pid, first['foreground'])
        self.assertEqual(os.readlink(f'/proc/{pid}/exe'), str(self.root / 'claude'))
        handle = os.pidfd_open(pid)
        self.addCleanup(os.close, handle)
        try:
            signal.pidfd_send_signal(handle, signal.SIGSTOP)
            deadline = time.monotonic() + 3
            with open(f'/proc/{pid}/stat') as stat:
                while stat.read().rsplit(')', 1)[1].split()[0] != 'T':
                    self.assertLess(time.monotonic(), deadline)
                    stat.seek(0)
            suspended = self._explain(pane, '--screen')
            self.assertEqual((suspended['foreground'], suspended['source'], suspended['state'], suspended['screen']['status']),
                             (pid, 'unknown', None, 'suspended'))
            self.assertIsNone(suspended['screen']['row'])
        finally:
            signal.pidfd_send_signal(handle, signal.SIGCONT)
        self._display(pane, feed, '', 'resumed')
        self.assertEqual(self._explain(pane, '--screen'), dict(live, frame=self.status(pane)['frame']))

    def test_program_reports_are_private_claims_not_requests_or_process_identity(self):
        fake = self.cli('open', '--', '/bin/bash', '-c',
                        r'''printf '\033]2;Gents\007\033[?1049hAgent done: permission needed'; exec -a gents /bin/cat''')
        self.cli('wait-output', fake, '3', '--screen', 'permission needed')
        self.assertEqual(json.loads(self.cli('reports', fake))['osc7501'], [])
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'\x1b]7501;state=idle:app=gents\x07\x1b]7501;?\x1b\\\x1b[5n')
reply = b''
while not reply.endswith(b'\x1b[0n'):
    reply += os.read(0, 256)
assert reply == b'\x1b]7501;?:states=idle,working,done,blocked,error:kinds=permission,question,auth\x1b\\\x1b[0n'
os.write(1, b'started')
assert os.read(0, 1) == b'a'
os.write(1, b'\x1b]7501;state=blocked:kind=permission:progress=100:id=child:msg=UHJpdmF0ZTogPHllcz7igaY=\x07asked')
assert os.read(0, 1) == b'b'
os.write(1, b'\x1b]7501;state=done:id=other\x07')
raise SystemExit(13)
''')
        self.cli('wait-output', pane, '3', '--screen', 'started')
        target = self.status(pane)['target']
        task = 'task:' + json.loads(self.cli('address', pane))['task']
        pin = ('--target', json.dumps(target))
        peer = self.connect(['program.reports'])
        with self.assertRaises(EOFError):
            self.connect(['events.subscribe'])(reports=dict(target=target))
        self.assertEqual(peer(reports=dict(target=dict(target, run='7' * 32))), {'refused': 'stale'})
        self.cli('reports', fake, *pin, failure='Stale')
        initial = json.loads(self.cli('reports', task, *pin))
        self.assertEqual(initial['target'], target)
        self.assertEqual([r['state'] for r in initial['osc7501']], ['idle'])
        self.assertIsNone(initial['exit'])
        cursor = self.events()['resume']
        self.cli('send', pane, data=b'a')
        self.cli('wait-output', pane, '3', '--screen', 'asked')
        before = self.status(pane)
        sample = peer(reports=dict(target=target))['reports']
        self.assertEqual(sample['frame'], before['frame'])
        child, root = sample['osc7501']
        self.assertEqual(root['state'], 'idle')
        self.assertLessEqual(child.pop('ageMs'), root['ageMs'])
        self.assertEqual(child, dict(id='child', state='blocked', kind='permission', progress=100,
                                     app='gents', inheritedFrom='', title='', message='Private: <yes>�'))
        self.assertEqual(self.events('--after', cursor)['events'], [])
        for args in [('events',), ('list',), ('capture', pane), ('jobs', pane), ('search',)]:
            self.assertNotIn('Private:', self.cli(*args))
        self.assertEqual(self.status(pane), before)
        self.assertEqual(json.loads(self.cli('reports', fake))['osc7501'], [])
        self.cli('send', pane, data=b'b')
        self.cli('wait', pane, '3')
        final = json.loads(self.cli('reports', task, *pin))
        self.assertEqual((final['exit'], final['eof']), (13, True))
        self.assertEqual([(r['state'], r['id']) for r in final['osc7501']], [('done', 'other')])

    def test_turn_timeline_is_separate_private_evidence_and_never_a_completion_receipt(self):
        other = self.cli('open', '--', '/bin/cat')
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
def report(text):
    os.write(1, b'\x1b]7501;' + text + b'\x07')
report(b'state=idle:app=private-name:title=SGVsbG8=')
report(b'state=blocked:id=private-child:kind=permission')
report(b'state=done:id=private-child')
os.write(1, b'prepared')
os.read(0, 1)
for text in (b'working:progress=1', b'working:progress=60', b'idle', b'working',
             b'blocked:kind=auth:msg=U2VjcmV0', b'working', b'done', b'done'):
    report(b'state=' + text)
os.write(1, b'finished')
os.read(0, 1)
report(b'state=working')
report(b'state=clear')
report(b'state=blocked')
os.write(1, b'\x1b]133;A\x07at-prompt')
os.read(0, 1)
report(b'state=working')
os.write(1, b'exiting')
os.read(0, 1)
os._exit(12)
''')
        self.cli('wait-output', pane, '3', '--screen', 'prepared')
        address = json.loads(self.cli('address', pane))
        target = address['target']
        args = ('reports', 'task:' + address['task'], '--timeline', '--target', json.dumps(target))
        self.cli('reports', other, *args[2:], failure='Stale')
        self.assertEqual(json.loads(self.cli('reports', other, '--timeline'))['steps'], [])
        rpc = self.connect(['program.timeline'])
        with self.assertRaises(EOFError):
            self.connect(['program.reports'])(report_timeline=dict(target=target))
        with self.assertRaises(EOFError):
            self.connect(['program.timeline'])(reports=dict(target=target))
        self.assertEqual(rpc(report_timeline=dict(target=dict(target, occupant='2'))), {'refused':'stale'})
        first = rpc(report_timeline=dict(target=target))['report_timeline']
        self.assertEqual(first['target'], target)
        self.assertNotIn('private', json.dumps(first))
        initial, = first['steps']
        self.assertEqual((initial['change'], initial['turn']), ('idle', None))
        self.assertFalse(first['evicted'])
        cursor = self.events()['resume']
        self.cli('send', pane, data=b'a')
        self.cli('wait-output', pane, '3', '--screen', 'finished')
        before = self.status(pane)
        report = json.loads(self.cli(*args))
        self.assertEqual((report['frame'], report['target']), (before['frame'], target))
        steps = report['steps'][::-1]
        self.assertEqual([s['change'] for s in steps], ['idle', 'working', 'idle', 'working', 'blocked', 'working', 'done'])
        self.assertEqual([s['turn'] for s in steps], [None] + [steps[1]['sequence']] * 6)
        self.assertEqual((steps[1]['progress'], steps[4]['kind']), (1, 'auth'))
        self.assertEqual([int(s['sequence']) for s in steps], list(range(1, 8)))
        self.assertTrue(all(a['ageMs'] >= b['ageMs'] for a, b in zip(steps, steps[1:])))
        for step in steps:
            self.assertEqual(set(step), {'sequence', 'turn', 'change', 'kind', 'progress', 'ageMs'})
        self.assertEqual(self.status(pane), before)
        self.assertEqual(self.events('--after', cursor)['events'], [])
        self.cli('send', pane, data=b'b')
        self.cli('wait-output', pane, '3', '--screen', 'at-prompt')
        rows = json.loads(self.cli(*args))['steps']
        self.assertEqual([(s['change'],s['turn']) for s in rows[:4]],
                         [('prompt','10'),('blocked','10'),('clear','8'),('working','8')])
        self.assertEqual(json.loads(self.cli('reports', pane))['osc7501'], [])
        self.cli('send', pane, data=b'c')
        self.cli('wait-output', pane, '3', '--screen', 'exiting')
        self.cli('send', pane, data=b'd')
        self.cli('wait', pane, '3')
        after = json.loads(self.cli(*args))
        self.assertEqual((after['exit'], after['eof']), (12, True))
        self.assertEqual([(s['change'], s['turn']) for s in after['steps'][:2]], [('ended','12'), ('working','12')])
        self.assertNotIn('private', json.dumps(after))
        self.assertNotIn('Secret', json.dumps(after))

    def test_timeline_loss_is_independent_of_report_eviction_and_survives_node_reconnect(self):
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os
for i in range(80):
    os.write(1, b'\x1b]7501;state=' + (b'idle' if i % 2 else b'working') + b'\x07')
os.write(1, b'ready')
os.read(0, 1)
''')
        self.cli('wait-output', pane, '3', '--screen', 'ready')
        target = self.status(pane)['target']
        def timeline():
            return json.loads(self.cli('reports', pane, '--timeline', '--target', json.dumps(target)))
        self.assertFalse(json.loads(self.cli('reports', pane))['evicted'])
        report = timeline()
        self.assertTrue(report['evicted'])
        self.assertEqual([int(s['sequence']) for s in report['steps']], list(range(80, 16, -1)))
        self.assertEqual({s['turn'] for s in report['steps']}, {'1'})
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual([s['sequence'] for s in timeline()['steps']], [s['sequence'] for s in report['steps']])
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '0')

    def _turn_reporter(self, *batches):
        pane = self.cli('open', '--purpose', 'Same private task', '--', '/usr/bin/python3', '-c', r'''
import os, sys, tty
tty.setraw(0)
for i, batch in enumerate(sys.argv[1:]):
    for state in batch.split():
        os.write(1, b'\x1b]7501;state=' + state.encode() + b'\x07')
    os.write(1, f'batch-{i}'.encode())
    assert os.read(0, 1) == b'+'
''', *batches)
        self.cli('wait-output', pane, '3', '--screen', 'batch-0')
        return pane

    def _completed(self, *args):
        return json.loads(self.cli('completed', *args))

    def _turn_pin(self, run, index=0):
        item = run['items'][index]
        return dict(task=run['task'], target=run['target'], sequence=item['sequence'], turn=item['turn'],
                    change=item['change'], revision=item['revision'])

    def _turn_edit(self, pin, action='open', failure=None):
        owner = pin['target']['instance']
        result = self.cli('completed', action, '--stdin', '--instance', owner['boot'], owner['keeper'],
                          data=json.dumps(pin).encode(), failure=failure)
        if failure:
            self.assertEqual(json.loads(result), {'refused': 'storage_blocked' if failure == 'StorageBlocked' else failure.lower()})
            return
        reply = json.loads(result)
        self.assertEqual({k:reply[k] for k in pin if k != 'revision'}, {k:v for k,v in pin.items() if k != 'revision'})
        self.assertEqual(reply['instance'], owner)
        self.assertIs(reply['read'], action == 'open')
        self.assertRegex(reply['revision'], '^[0-9a-f]{64}$')
        return reply

    def test_completed_turns_only_open_observed_root_results_without_superseding_older_ones(self):
        pane = self._turn_reporter(
            'idle done error working:id=helper done:id=helper working:app=one done:app=two blocked clear done working idle',
            'working:progress=7 blocked:kind=auth done:msg=U2VjcmV0 done error idle',
            'blocked error working')
        address = json.loads(self.cli('address', pane))
        owner = address['target']['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        self.assertEqual(self._completed(*guard), dict(instance=owner, revision=json.loads(self.cli('tabs'))['layout']['revision'],
                         eligible=1, scanned=1, unavailable=0, evicted=0, limited=False, unread=0, runs=[]))
        self.cli('send', pane, data=b'+')
        self.cli('wait-output', pane, '3', '--screen', 'batch-1')
        page = self._completed()
        run, = page['runs']
        self.assertEqual({k:run[k] for k in ('task', 'target', 'space', 'tab')},
                         {k:address[k] for k in ('task', 'target', 'space', 'tab')})
        item, = run['items']
        self.assertEqual((run['state'], run['evicted'], item['change'], item['read'], page['unread']),
                         ('open', False, 'done', False, 1))
        self.assertGreaterEqual(item['ageMs'], 0)
        first = self._turn_pin(run)
        self.assertRegex(first['revision'], '^[0-9a-f]{64}$')
        self.cli('send', pane, data=b'+')
        self.cli('wait-output', pane, '3', '--screen', 'batch-2')
        before = self.status(pane), self.events('--personal')
        timeline = json.loads(self.cli('reports', pane, '--timeline'))['steps']
        page = self._completed(*guard)
        run, = page['runs']
        self.assertEqual([(i['change'], i['read']) for i in run['items']], [('error', False), ('done', False)])
        self.assertEqual(page['unread'], 2)
        self.assertEqual(self._turn_pin(run, 1), first)
        self.assertFalse((self.root / 'state/gentrix-desktop/turn-reads').exists())
        for pin, changes in [(first, ['done', 'blocked', 'working', 'idle', 'working']),
                             (self._turn_pin(run), ['error', 'blocked'])]:
            opened = self._turn_edit(pin)
            self.assertFalse(opened['evicted'])
            self.assertNotIn('Secret', json.dumps([page, opened]))
            self.assertEqual([s['change'] for s in opened['steps']], changes)
            def evidence(steps):
                return [{k:v for k,v in s.items() if k != 'ageMs'} for s in steps]
            self.assertEqual(evidence(opened['steps']), evidence(s for s in timeline if s['turn'] == pin['turn']))
        self.assertEqual(self._completed()['unread'], 0)
        self.assertEqual((self.status(pane), self.events('--personal')), before)

    def test_completed_turn_marks_pin_identical_runs_and_reject_stale_windows_after_undo(self):
        panes = [self._turn_reporter('idle working done') for _ in range(2)]
        runs = self._completed()['runs']
        self.assertEqual([r['target']['pane'] for r in runs], panes)
        x, y = map(self._turn_pin, runs)
        self.assertEqual((x['sequence'], x['turn']), (y['sequence'], y['turn']))
        self.assertNotEqual(x['revision'], y['revision'])
        for change in (dict(task=y['task']), dict(target=y['target']), dict(revision=y['revision']),
                       dict(sequence='4'), dict(turn='1'), dict(change='error')):
            self._turn_edit(dict(x, **change), failure='Stale')
        self._turn_edit(x, 'unread', 'Stale')
        self._turn_edit(dict(x, read=True), failure='Invalid')
        data = json.dumps(x).encode()
        self.cli('completed', 'open', '--stdin', data=data, failure='Gentrix')
        self.assertEqual(self._completed()['unread'], 2)
        read = dict(x, revision=self._turn_edit(x)['revision'])
        self.assertEqual(self._turn_edit(read)['revision'], read['revision'])
        self._turn_edit(y)  # The other run's original selection remains valid.
        self.assertEqual(self._completed()['unread'], 0)
        undo = self._turn_edit(read, 'unread')
        self.assertNotEqual(undo['revision'], x['revision'])
        stop(self.node)
        self.node = self.service('gentrix-node')
        self._turn_edit(x, failure='Stale')
        self._turn_edit(read, failure='Stale')
        page = self._completed()
        self.assertEqual(page['unread'], 1)
        self.assertEqual([r['items'][0]['read'] for r in page['runs']], [False, True])
        self.assertEqual(self._turn_pin(page['runs'][0]), dict(x, revision=undo['revision']))
        self.assertEqual([self.status(p)['grants']['writer']['generation'] for p in panes], ['0', '0'])

    def test_completed_turn_racing_readers_share_only_private_marks_and_damage_preserves_preview(self):
        pane = self._turn_reporter('working:app=private-app error:msg=U2VjcmV0')
        run, = self._completed()['runs']
        pin = self._turn_pin(run)
        target = pin['target']
        owner = target['instance']
        args = [BIN / 'gentrix', 'completed', 'open', '--stdin', '--instance', owner['boot'], owner['keeper']]
        before = self.status(pane), self.events('--personal'), self.cli('journal')
        with ThreadPoolExecutor(2) as workers:
            replies = list(workers.map(lambda _: sp.run(args, input=json.dumps(pin).encode(), env=self.env,
                           cwd=self.root, capture_output=True, timeout=10), range(2)))
        winner, = [json.loads(p.stdout) for p in replies if not p.returncode]
        loser, = [p for p in replies if p.returncode]
        self.assertIn(json.loads(loser.stdout), [{'refused':'stale'}, {'refused':'busy'}])
        self.assertRegex(loser.stderr, b'Stale|Busy')
        read = dict(pin, revision=winner['revision'])
        record = self.root / 'state/gentrix-desktop/turn-reads'
        requests = record.with_name('request-reads')
        self.assertFalse(requests.exists())
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
        content = record.read_bytes()
        for private in (pin['task'], pane, target['run'], owner['keeper'], run['tab'], run['space'],
                        'Same private task', 'private-app', 'Secret', 'U2VjcmV0'):
            self.assertNotIn(private.encode(), content)
        requests.write_bytes(b'damaged unrelated requests')
        self.assertEqual(self._completed()['unread'], 0)
        self.assertEqual(self._turn_pin(self._completed()['runs'][0]), read)
        record.write_bytes(content[:-1])
        page = self._completed()
        item, = page['runs'][0]['items']
        self.assertEqual((page['unread'], item['read'], item['revision']), (None, None, None))
        self.assertEqual(self._turn_pin(page['runs'][0]), dict(pin, revision=None))
        self._turn_edit(read, 'unread', 'StorageBlocked')
        self._turn_edit(pin, failure='StorageBlocked')
        self.assertEqual(record.read_bytes(), content[:-1])
        self.assertEqual(requests.read_bytes(), b'damaged unrelated requests')
        self.assertEqual((self.status(pane), self.events('--personal'), self.cli('journal')), before)

    def test_completed_turn_eviction_and_terminal_reset_invalidate_exact_evidence(self):
        pane = self._turn_reporter('working done', 'working idle ' * 33 + 'clear working done', 'working done')
        first = self._turn_pin(self._completed()['runs'][0])
        self.cli('send', pane, data=b'+')
        self.cli('wait-output', pane, '3', '--screen', 'batch-1')
        page = self._completed()
        run, = page['runs']
        self.assertEqual((page['evicted'], run['evicted'], page['unread']), (1, True, 1))
        self._turn_edit(first, failure='Stale')
        second = self._turn_pin(run)
        opened = self._turn_edit(second)
        self.assertTrue(opened['evicted'])
        self.assertEqual([s['change'] for s in opened['steps']], ['done', 'working'])
        fd, client = self.terminal('terminal', pane, 'reset')
        until(fd, b'[Cancel]: ')
        os.write(fd, f'reset {pane}\n'.encode())
        self.assertEqual(client.wait(timeout=5), 0)
        empty = self._completed()
        self.assertEqual((empty['runs'], empty['evicted'], empty['unread']), ([], 1, 0))
        self.cli('send', pane, data=b'+')
        self.cli('wait-output', pane, '3', '--screen', 'batch-2')
        self._turn_edit(dict(second, revision=opened['revision']), 'unread', 'Stale')
        latest = self._completed()
        self.assertEqual(latest['unread'], 1)
        self.assertGreater(int(self._turn_pin(latest['runs'][0])['sequence']), int(second['sequence']))

    def test_open_block_scan_limits_reads_before_counting_coverage(self):
        group = self.cli('space-new', 'Private workspace')
        home = json.loads(self.cli('tabs'))['layout']['space']
        def add(name):
            root = self.root / name / 'private-root'
            root.mkdir(parents=True)
            return self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
        first, second = add('one'), add('two')
        here = self.cli('project-open', first, home)
        target = self.cli('project-open', first, group)
        other = self.cli('project-open', second, group)
        raw = self.cli('open', '--space', group, '--purpose', 'private-name', '--', '/bin/sh', '-i')
        for pane in (target, other, raw):
            self.cli('send', pane, data=br"printf '\033]7501;state=blocked:id=private-app\007rea%s\n' dy" + b'\n')
            self.cli('wait-output', pane, '3', '--screen', 'ready')
        addresses = {p: json.loads(self.cli('address', p)) for p in (here, target, other, raw)}
        revision = json.loads(self.cli('tabs'))['layout']['revision']
        owner = addresses[here]['target']['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        def scan(*args):
            text = self.cli('search-blocked', '--open', *args, *guard)
            self.assertNotIn('private', text.lower())
            report = json.loads(text)
            self.assertEqual(report['state'], 'open')
            self.assertEqual(report['instance'], owner)
            self.assertEqual(report['scanned'], report['eligible'])
            return report, [r['target']['pane'] for r in report['results']]
        report, all_hits = scan('--layout', revision)
        self.assertIsNone(report['space'])
        self.assertNotIn('project', report)
        self.assertEqual((report['scanned'], all_hits), (4, [target, other, raw]))
        report, hits = scan('--project', first, '--space', group, '--layout', revision)
        self.assertEqual((report['project'], report['space'], report['eligible'], hits), (first, group, 1, [target]))
        report, hits = scan('--project', 'unbound')
        self.assertEqual((report['project'], report['eligible'], hits), ('unbound', 1, [raw]))
        for args in (('--open', '--project'), ('--open', '--state', 'open'), (group, '--space', home),
                     ('--open', '--space', home, '--space', group), (group, '--project', first)):
            self.cli('search-blocked', *args, failure='Gentrix')
        self.cli('search-blocked', '--open', '--space', 'f' * 32, failure='Missing')
        self.cli('park', addresses[target]['tab'], '1', 'unlimited')
        self.cli('search-blocked', '--open', '--layout', revision, failure='Stale')
        report, hits = scan('--project', first)
        self.assertEqual((report['eligible'], hits), (1, []))
        self.assertEqual(scan('--space', group)[1], [other, raw])

    def test_search_includes_this_space_or_blocked_elsewhere_without_report_text(self):
        group = self.cli('space-new', 'Private workspace')
        here = self.cli('open', '--space', group, '--purpose', 'private-purpose', '--', '/bin/cat')
        fake = self.cli('open', '--', '/bin/sh', '-c', r"printf '\033]2;blocked\007permission needed'; exec /bin/cat")
        self.cli('wait-output', fake, '3', '--screen', 'permission needed')
        peer = self.cli('split', fake, 'right', '1', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
for n in range(65):
    os.write(1, f'\x1b]7501;state=done:id={n}\x07'.encode())
os.write(1, b'\x1b]7501;state=blocked:id=private-id:app=private-app:msg=UHJpdmF0ZQ==\x07')
os.write(1, b'\x1b]7501;state=blocked:id=private-id/k:kind=auth\x07\x1b]7501;state=working\x07ready')
assert os.read(0, 1) == b'a'
os.write(1, b'\x1b]7501;state=clear:id=private-id\x07cleared')
os.read(0, 1)
''')
        self.cli('wait-output', peer, '3', '--screen', 'ready')
        local, remote = [json.loads(self.cli('address', p)) for p in (here, peer)]
        target = remote['target']
        owner = target['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        revision = json.loads(self.cli('tabs'))['layout']['revision']
        before = self.events(), self.status(peer), self.cli('journal')
        rpc = self.connect(['program.blocked'])
        claim = rpc(blocked_reports=dict(target=target))['blocked_reports']
        self.assertGreaterEqual(claim.pop('newestAgeMs'), 0)
        self.assertEqual(claim, dict(target=target, frame=before[1]['frame'], count=2, evicted=True))
        self.assertEqual(rpc(blocked_reports=dict(target=dict(target, run='1' * 32))), {'refused': 'stale'})
        with self.assertRaises(EOFError):
            rpc(reports=dict(target=target))
        with self.assertRaises(EOFError):
            self.connect(['program.reports'])(blocked_reports=dict(target=target))
        def scan(*args):
            raw = self.cli('search-blocked', group, *args, *guard)
            self.assertNotIn('private', raw.lower())
            self.assertNotIn('auth', raw)
            return json.loads(raw)
        result = scan('--layout', revision)
        self.assertEqual((result['space'], result['revision'], result['instance']), (group, revision, owner))
        self.assertEqual((result['eligible'], result['scanned'], result['unavailable'], result['evicted'], result['limited']),
                         (2, 2, 0, 1, False))
        a, b = result['results']
        def identity(record):
            return {k:record[k] for k in ('space', 'task', 'target', 'tab')}
        self.assertEqual(a, dict(identity(local), blocked=None))
        self.assertGreaterEqual(b['blocked'].pop('newestAgeMs'), 0)
        self.assertEqual(b, dict(identity(remote), blocked=dict(frame=claim['frame'], count=2, evicted=True)))
        self.assertEqual((self.events(), self.status(peer), self.cli('journal')), before)
        hold = json.loads(self.cli('park', remote['tab'], '2', 'unlimited'))['changed']['hold']
        self.cli('search-blocked', group, '--layout', revision, failure='Stale')
        self.cli('search-blocked', 'f' * 32, failure='Missing')
        self.cli('search-blocked', group, '--layout', '01', failure='Gentrix')
        self.assertEqual([r['target'] for r in scan()['results']], [local['target'], target])
        self.cli('recover', remote['tab'], '3', hold['operation'])
        self.cli('send', peer, data=b'a')
        self.cli('wait-output', peer, '3', '--screen', 'cleared')
        cleared = scan()
        self.assertEqual(cleared['results'], [a])
        self.assertEqual(cleared['evicted'], 1)

    def test_pressure_alerts_are_instance_bound_and_quiet_wait_is_cancellable(self):
        pane = self.cli('open', '--purpose', 'private-pressure', '--', '/bin/cat')
        before = self.status(pane)
        instance = before['target']['instance']
        guard = ('--instance', instance['boot'], instance['keeper'])
        for method in ['pressure.follow', 'run.pressure']:
            with self.assertRaises(EOFError):
                self.connect([method])(follow_pressure=dict(instance=instance))
        peer = self.connect(['run.pressure', 'pressure.follow', 'view.attach'])
        wrong = dict(instance, keeper='7' * 32)
        self.assertEqual(peer(follow_pressure=dict(instance=wrong)), {'refused': 'stale'})
        self.assertEqual(peer(follow_pressure=dict(instance=instance, after='999999999')), {'refused': 'gap'})
        snapshot = peer(follow_pressure=dict(instance=instance))['pressure_alerts']
        self.assertEqual(snapshot['instance'], instance)
        peer(attach=dict(target=before['target']))
        self.assertEqual(peer(follow_pressure=dict(instance=instance, after=snapshot['revision'])), {'refused': 'busy'})
        self.cli('pressure', '--alerts', failure='Gentrix · local runtime')
        self.cli('pressure', '--alerts', '--after', '01', *guard, failure='Gentrix · local runtime')
        self.cli('pressure', '--alerts', '--after', '999999999', *guard, failure='Gap')
        args = ('pressure', '--alerts')
        raw = self.cli(*args, *guard)
        self.assertNotIn('private-pressure', raw)
        self.assertNotIn(pane, raw)
        live = json.loads(raw)
        self.assertEqual(live['instance'], instance)
        self.assertGreaterEqual(int(live['revision']), int(snapshot['revision']))
        # An actual host event can legitimately win the race with closing
        # the reader. In that case wait on its new revision instead.
        for _ in range(3):
            proc = sp.Popen([BIN / 'gentrix', *args, '--after', live['revision'], *guard],
                            env=self.env, cwd=self.root, stdout=sp.PIPE, stderr=sp.DEVNULL)
            self.addCleanup(stop, proc)
            if select.select([proc.stdout], [], [], .15)[0]:
                out, _ = proc.communicate(timeout=2)
                self.assertEqual(proc.returncode, 0)
                changed = json.loads(out)
                self.assertGreater(int(changed['revision']), int(live['revision']))
                live = changed
                continue
            proc.stdout.close()
            self.assertNotEqual(proc.wait(timeout=2), 0)
            break
        else:
            self.fail('pressure subscription did not sleep between samples')
        self.assertEqual(self.status(pane)['grants'], before['grants'])

    def _feed(self, *args, explain=False, pin=(), pipesize=-1):
        flags = ['--explain'] if explain else []
        proc = sp.Popen([BIN / 'gentrix', 'events', *args, '--follow', *flags, *pin], env=self.env,
                        cwd=self.root, stdout=sp.PIPE, stderr=sp.DEVNULL, bufsize=0, pipesize=pipesize)
        self.addCleanup(stop, proc)
        return proc

    def _line(self, proc):
        self.assertTrue(select.select([proc.stdout], [], [], 3)[0], 'no flushed event page')
        line = proc.stdout.readline()
        self.assertTrue(line.endswith(b'\n'), line)
        return json.loads(line)

    def test_follow_stream_keeps_one_tab_across_pages_and_stops_on_connection_loss(self):
        pane = self.cli('open', '--', '/bin/cat')
        other = self.cli('open', '--', '/bin/cat')
        tab = json.loads(self.cli('address', pane))['tab']
        before = self.status(pane)
        instance = before['target']['instance']
        pin = ('--instance', instance['boot'], instance['keeper'])
        feed = self._feed('--tab', tab, explain=True, pin=pin)
        cut = self._line(feed)
        self.assertEqual(cut, self.events('--tab', tab))
        self.assertNotIn(other, str(cut))
        self.cli('resize', other, '93', '29')
        self.assertFalse(select.select([feed.stdout], [], [], .1)[0])
        for action in [('split', pane, 'right', '1', '--', '/bin/cat'), ('park', tab, '2', 'unlimited')]:
            self.cli(*action)
            page = self._line(feed)
            self.assertEqual(page, self.events('--after', cut['resume'], '--explain'))
            self.assertIsNone(page['snapshot'])
            self.assertNotIn(other, str(page))
            self.assertEqual(len(page['explanations']), 1)
            cut = page
        hold = page['events'][0]['activity']['changed']['hold']['operation']
        self.assertEqual(self.status(pane)['grants'], before['grants'])
        stop(self.node)
        self.assertNotEqual(feed.wait(timeout=3), 0)
        self.assertEqual(feed.stdout.read(), b'')
        self.node = self.service('gentrix-node')
        self.cli('recover', tab, '3', hold)
        resumed = self._feed('--after', cut['resume'], pin=pin)
        self.assertEqual(self._line(resumed), self.events('--after', cut['resume']))
        resumed.stdout.close()
        self.assertNotEqual(resumed.wait(timeout=2), 0)
        self.assertEqual(self.status(pane)['grants'], before['grants'])
        for bad in [('--after', cut['resume'], '--wait', '1'), ('--personal',), ('--follow',),
                    ('--after', cut['resume'], '--wait-change'), ('--tab', tab, '--after', cut['resume'])]:
            self.assertEqual(self.cli('events', *bad, '--follow', failure='Gentrix ·'), '')

    def test_follow_from_empty_desk_never_rebases_an_old_cursor_on_keeper_loss(self):
        feed = self._feed()
        cut = self._line(feed)
        self.assertEqual(cut, self.events())
        pane = self.cli('open', '--', '/bin/cat')
        opened = self._line(feed)
        self.assertEqual(opened, self.events('--after', cut['resume']))
        self.assertEqual(opened['events'][0]['activity']['opened']['program']['target']['pane'], pane)
        stop(self.keeper)
        self.assertNotEqual(feed.wait(timeout=3), 0)
        self.assertEqual(feed.stdout.read(), b'')
        stop(self.node)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('events', '--after', opened['resume'], '--follow', failure='Stale')),
                         {'refused': 'stale'})
        self.assertEqual(json.loads(self.cli('events', '--tab', 'e' * 32, '--follow', failure='Missing')),
                         {'refused': 'missing'})

    def test_wait_change_is_scoped_cancellable_and_returns_just_one_page(self):
        left = self.cli('open', '--', '/bin/cat')
        tab = json.loads(self.cli('address', left))['tab']
        right = self.cli('open', '--', '/bin/cat')
        before = self.status(left)
        snap = self.events('--tab', tab)
        after = snap['snapshot']['cursor']
        for only in ['events.subscribe', 'events.follow']:
            peer = self.connect([only])
            with self.assertRaises(EOFError):
                peer(follow_events=dict(after=after))
        peer = self.connect(['events.subscribe', 'events.follow', 'view.attach'])
        self.assertEqual(peer(follow_events=dict(after=dict(after, sequence='999'))), {'refused': 'gap'})
        self.assertEqual(peer(follow_events=dict(after=dict(after, keeper='7' * 32))), {'refused': 'stale'})
        self.assertEqual(peer(follow_events=dict(after=dict(after, tab='7' * 32))), {'refused': 'missing'})
        peer(attach=dict(target=self.status(right)['target']))
        self.assertEqual(peer(follow_events=dict(after=after)), {'refused': 'busy'})

        def subscribe():
            proc = sp.Popen([BIN / 'gentrix', 'events', '--after', snap['resume'], '--wait-change', '--explain'],
                            env=self.env, cwd=self.root, stdout=sp.PIPE, stderr=sp.DEVNULL)
            self.addCleanup(stop, proc)
            return proc

        request = dict(version=1, capability='events.subscribe', scope=dict(tab=dict(instance=before['target']['instance'], id=tab)),
                       page=dict(after=snap['resume'], waitChange=True))
        def follow():
            proc = sp.Popen([BIN / 'gentrix', 'observe'], env=self.env, cwd=self.root,
                            stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL)
            self.addCleanup(stop, proc)
            proc.stdin.write(json.dumps(request).encode())
            proc.stdin.close()
            proc.stdin = None
            return proc
        cancelled, live = subscribe(), subscribe()
        abandoned, typed = follow(), follow()
        self.cli('resize', right, '98', '23')
        self.assertFalse(select.select([p.stdout for p in (cancelled, live, abandoned, typed)], [], [], 0.15)[0])
        # Loss of the pipe reader must not leave an orphan awaiting future work.
        for proc in (cancelled, abandoned):
            proc.stdout.close()
            self.assertNotEqual(proc.wait(timeout=2), 0)
        self.assertEqual(self.events('--after', snap['resume'], '--wait', '1')['events'], [])
        child = self.cli('split', left, 'right', '1', '--', '/bin/cat')
        out, _ = live.communicate(timeout=3)
        self.assertEqual(live.returncode, 0)
        page = json.loads(out)
        self.assertEqual(page, self.events('--after', snap['resume'], '--explain'))
        data, _ = typed.communicate(timeout=3)
        self.assertEqual(typed.returncode, 0)
        self.assertEqual(json.loads(data), dict(page, next=dict(request, page=dict(after=page['resume'], waitChange=True))))
        event, = page['events']
        self.assertEqual(event['activity']['opened']['program']['target']['pane'], child)
        self.assertNotIn(right, out.decode())
        self.assertEqual(self.status(left)['grants'], before['grants'])
        self.assertEqual(self.events('--after', snap['resume'], '--wait-change', '--explain'), page)
        self.cli('events', '--after', snap['resume'], '--wait-change', '--wait', '20', failure='Gentrix · local runtime')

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
        explained = self.events('--after', cut['resume'], '--explain')
        opened, parked, recovered = explained['explanations']
        self.assertIn(left, opened['scope'])
        self.assertIn(sibling, opened['scope'])
        self.assertIn(hold['operation'], parked['scope'])
        self.assertIn('Recover', parked['undo'])
        self.assertIn('new hold', recovered['undo'])
        self.assertNotIn(other, str(explained))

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
        review = dict(review_arrangement=dict(tab=tab, expected='3', direction='undo'))
        for method in ['pane.arrange', 'pane.arrange_history']:
            with self.assertRaises(EOFError):
                self.connect([method])(**review)
        capable = self.connect(['pane.arrange', 'pane.arrange_history'])
        preview = capable(**review)['arrangement_review']
        self.assertEqual(preview['source'], OP)
        self.assertEqual(preview['after']['root']['pane'], left)
        undo = '9' * 32
        command = ('arrange', tab, '3', '--operation', undo, 'undo', OP)
        mark = self.events('--tab', tab)['resume']
        self.assertEqual(self.cli(*command), self.cli(*command))
        page = self.events('--after', mark, '--explain')
        event, = page['events']
        self.assertEqual(event['activity'], {'rearranged': dict(operation=undo, revision='4')})
        self.assertIn('undo', page['explanations'][0]['undo'])
        self.assertEqual(legacy(tabs={}), {'refused': 'unsupported'})
        self.assertEqual(json.loads(self.cli('tabs'))['layout']['tabs'][0], preview['after'])

    def test_group_requires_both_capabilities_and_older_peers_never_reorder_forks(self):
        a = self.cli('open', '--', '/bin/cat')
        b = self.cli('split', a, 'right', '1', '--', '/bin/cat')
        self.cli('split', b, 'below', '2', '--', '/bin/cat')
        methods = ['tab.inspect', 'layout.saved', 'events.subscribe', 'task.search', 'run.inspect',
                   'space.list', 'pane.arrange', 'pane.arrange_history']
        legacy = self.connect(methods)
        layout = legacy(tabs={})['tabs']['layout']
        tab = layout['tabs'][0]['id']
        intent = dict(instance=layout['instance'], operation=OP, tab=tab, expected='3',
                      change=dict(arrange=dict(place_group=dict(pane=a, side='above', fork='3'))))
        for method in ('pane.arrange', 'pane.arrange_group'):
            with self.assertRaises(EOFError):
                self.connect([method])(edit=intent)
        self.cli('inspect', OP, failure='Missing')
        both = self.connect([*methods, 'pane.arrange_group'])
        self.assertEqual(both(edit=intent)['changed']['revision'], '4')
        for rpc in (legacy, both):
            for result in (rpc(tabs={}), rpc(saved={}), rpc(observe=dict(tab=tab)), rpc(destinations={})):
                if rpc is legacy:
                    self.assertEqual(result, {'refused':'unsupported'})
                else:
                    self.assertNotIn('refused', result)
            self.assertEqual(len(rpc(list={})['inventory']), 3)
        self.cli('arrange', tab, '4', 'undo', OP)
        self.assertEqual(legacy(tabs={})['tabs']['layout']['tabs'][0]['revision'], '5')
        redo = dict(tab=tab, expected='5', direction='redo')
        self.assertEqual(legacy(review_arrangement=redo), {'refused':'unsupported'})
        after = both(review_arrangement=redo)['arrangement_review']['after']
        self.assertEqual([s['fork'] for s in after['splits']], ['4','3'])
        self.cli('arrange', tab, '5', 'redo', OP)
        self.assertEqual(self.cli('split', a, 'left', '6', '--', '/bin/cat'), self.events()['snapshot']['layout']['tabs'][0]['splits'][-1]['target']['pane'])
        self.assertEqual([s['fork'] for s in both(tabs={})['tabs']['layout']['tabs'][0]['splits']], ['4','3','7'])

    def test_transfer_routes_both_scopes_then_program_changes_to_destination(self):
        moved = self.cli('open', '--', '/bin/cat')
        remaining = self.cli('split', moved, 'right', '1', '--', '/bin/cat')
        anchor = self.cli('open', '--', '/bin/cat')
        self.cli('open', '--', '/bin/cat')
        methods = ['events.subscribe', 'tab.inspect', 'layout.saved', 'task.search', 'task.resolve',
                   'run.inspect', 'space.list', 'pane.arrange']
        legacy = self.connect(methods)
        rpc = self.connect(methods + ['pane.transfer'])
        initial = legacy(tabs={})['tabs']['layout']
        source, dest, unrelated = [t['id'] for t in initial['tabs']]
        target = initial['tabs'][0]['root']
        self.assertEqual(target['pane'], moved)

        def cursor(tab):
            return rpc(observe=dict(tab=tab))['observation']['cursor']

        def changes(after):
            return rpc(events=dict(after=after, millis=0))['events']['events']

        global_cut, left, right, other = map(cursor, [None, source, dest, unrelated])
        owner = initial['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        tab_wait = sp.Popen([BIN / 'gentrix', 'wait-close', source, '30', *guard], env=self.env,
                            cwd=self.root, stdout=sp.PIPE, stderr=sp.PIPE)
        self.addCleanup(stop, tab_wait)
        observing = sp.Popen([BIN / 'gentrix', 'wait-close', '--observe', source, '30', *guard],
                             env=self.env, cwd=self.root, stdout=sp.PIPE, stderr=sp.PIPE)
        self.addCleanup(stop, observing)
        beside = dict(tab=dict(tab=dest, revision='1'), anchor=anchor, side='left')
        request = dict(operation=OP, instance=initial['instance'], layout=initial['revision'],
                       source=dict(tab=source, revision='2'), pane=moved, retire=False,
                       destination=dict(beside=beside))
        with self.assertRaises(EOFError):
            self.connect(['pane.arrange'])(transfer_pane=request)
        stale = dict(request, instance=dict(initial['instance'], keeper='b' * 32))
        self.assertEqual(rpc(transfer_pane=stale), {'refused': 'stale'})
        for invalid in [dict(layout='0'), dict(source=dict(tab=source, revision='0')),
                        dict(destination=dict(new=dict(tab=source))),
                        dict(destination=dict(beside=dict(beside, anchor=moved))),
                        dict(retire=True, destination=dict(new=dict(tab='a' * 32)))]:
            self.assertEqual(rpc(transfer_pane=dict(request, **invalid)), {'refused': 'invalid'})
        self.assertEqual(rpc(inspect=dict(operation=OP)), {'refused': 'missing'})
        self.assertEqual(rpc(tabs={})['tabs']['layout'], initial)
        result = rpc(transfer_pane=request)
        post = dict(source=dict(tab=source, revision='3'), destination=dict(tab=dest, revision='2'))
        self.assertEqual(result, {'transferred_pane': dict(request=request, **post,
                         layout=str(int(initial['revision']) + 2))})
        self.assertEqual(rpc(transfer_pane=request), result)
        self.assertEqual(rpc(inspect=dict(operation=OP)), result)
        altered = dict(request, destination=dict(beside=dict(beside, side='below')))
        self.assertEqual(rpc(transfer_pane=altered), {'refused': 'conflict'})
        layout = rpc(tabs={})['tabs']['layout']
        self.assertEqual(layout['retired'], [])
        self.assertEqual(rpc(saved={})['saved']['layout'], layout)
        for response in (legacy(tabs={}), legacy(saved={}), legacy(destinations={}),
                         legacy(observe=dict(tab=source)), legacy(observe=dict(tab=None)),
                         legacy(inspect=dict(operation=OP)), legacy(events=dict(after=left, millis=0))):
            self.assertEqual(response, {'refused': 'unsupported'})
        self.assertEqual(legacy(resolve=dict(pane=moved))['located']['tab'], dest)

        self.cli('resize', moved, '101', '33')
        outgoing, incoming, resized = changes(global_cut)
        self.assertEqual([e['tab'] for e in (outgoing, incoming, resized)], [source, dest, dest])
        self.assertEqual(int(incoming['sequence']), int(outgoing['sequence']) + 1)
        for event in (outgoing, incoming):
            self.assertEqual(event['activity'], {'transferred': dict(
                operation=OP, pane=moved, retired=False, **post)})
        program = resized['activity']['program']
        self.assertEqual(program['target'], target)
        self.assertEqual(program['size'], dict(cols=101, rows=33))
        self.assertEqual(changes(left), [outgoing])
        self.assertEqual(changes(right), [incoming, resized])
        for tab, panes in [(source, {remaining}), (dest, {anchor, moved})]:
            programs = rpc(observe=dict(tab=tab))['observation']['programs']
            self.assertEqual({p['target']['pane'] for p in programs}, panes)

        # The old source cursor must see the operation that retires its tab.
        self.assertIsNone(tab_wait.poll())
        self.assertIsNone(observing.poll())
        left, right = cursor(source), cursor(dest)
        last = dict(operation='2' * 32, instance=initial['instance'], layout=layout['revision'],
                    source=post['source'], pane=remaining, retire=True,
                    destination=dict(beside=dict(beside, tab=post['destination'])))
        merged = rpc(transfer_pane=last)
        source_cut = dict(tab=source, revision='4')
        dest_cut = dict(tab=dest, revision='3')
        self.assertEqual(merged, {'transferred_pane': dict(request=last, source=source_cut,
                         destination=dest_cut, layout=str(int(layout['revision']) + 2))})
        for token, tab in [(left, source), (right, dest)]:
            event, = changes(token)
            self.assertEqual(event['tab'], tab)
            self.assertEqual(event['activity'], {'transferred': dict(operation=last['operation'],
                             pane=remaining, source=source_cut, destination=dest_cut, retired=True)})
        self.assertEqual(changes(other), [])
        self.assertEqual(rpc(observe=dict(tab=source)), {'refused': 'missing'})
        out, err = tab_wait.communicate(timeout=3)
        self.assertNotEqual(tab_wait.returncode, 0)
        self.assertEqual(out, b'')
        self.assertIn(b'retired', err)
        out, err = observing.communicate(timeout=3)
        self.assertNotEqual(observing.returncode, 0)
        self.assertIn(b'retired', err)
        self.assertEqual(json.loads(out), {'refused': 'retired'})
        self.assertEqual(self.cli('wait-close', source, '0', *guard, failure='retired'), '')
        for command in (['wait'], ['wait-close', '--pane']):
            for key in ('3' * 32, 'task:' + '3' * 32):
                self.assertEqual(self.cli(*command, key, '0', *guard, failure='Missing'), '')
                refusal = self.cli(command[0], '--observe', *command[1:], key, '0', *guard, failure='Missing')
                self.assertEqual(json.loads(refusal), {'refused': 'missing'})
        for tab, reason in [(source, 'retired'), ('3' * 32, 'Missing')]:
            out = self.cli('wait-close', '--observe', tab, '0', *guard, failure=reason)
            self.assertEqual(json.loads(out), {'refused': reason.lower()})
        self.assertEqual(json.loads(self.cli('wait-close', '--observe', '--pane', moved, '0', *guard)),
                         dict(until='pane', observed=False, target=target, instance=owner, tab=dest, operation=None, closure=None))
        self.cli('wait-close', dest, '0', *guard, failure='timed out')
        self.cli('wait-close', '--pane', remaining, '0', *guard, failure='timed out')
        self.cli('wait-close', '3' * 32, '0', *guard, failure='Missing')
        final = rpc(tabs={})['tabs']['layout']
        self.assertEqual(final['retired'], [source_cut])
        scoped = rpc(observe=dict(tab=dest))['observation']['layout']
        self.assertEqual(scoped['retired'], [])
        self.assertEqual(legacy(tabs={}), {'refused': 'unsupported'})
        stop(self.node)
        self.node = self.service('gentrix-node')
        rpc = self.connect(methods + ['pane.transfer'])
        self.assertEqual(rpc(saved={})['saved']['layout'], final)
        self.assertEqual(rpc(transfer_pane=request), result)
        self.assertEqual(rpc(inspect=dict(operation=last['operation'])), merged)
        self.assertEqual(rpc(tabs={})['tabs']['layout'], final)

    def test_retired_tab_follow_drains_queued_pages_before_refusing_a_quiet_cursor(self):
        from layout import transfer_args
        pane, anchor = [self.cli('open', '--', '/bin/cat') for _ in range(2)]
        layout = self.events()['snapshot']['layout']
        src, dst = [t['id'] for t in layout['tabs']]
        cut = self.events('--tab', src)
        dest_feed = self._feed('--tab', dst)
        dest_cut = self._line(dest_feed)
        rpc = self.connect(['view.attach', 'terminal.resize'])
        view = rpc(attach=dict(target=self.status(pane)['target']))['attached']['view']
        generation = rpc(grant=dict(view=view, right='size', expected='0'))['granted']['generation']
        for i in range(64):
            size = dict(cols=90 + i % 2, rows=31)
            self.assertEqual(rpc(resize=dict(view=view, generation=generation, size=size))['status']['size'], size)
        plan = json.loads(self.cli('move-pane-review', src, '1', pane, 'beside', dst, '1', anchor, 'left'))
        self.cli(*transfer_args(plan['request']))
        scope = dict(tab=dict(instance=layout['instance'], id=src))
        request = dict(version=1, capability='events.subscribe', scope=scope)
        def observe(read, failure=None):
            return json.loads(self.cli('observe', data=json.dumps(read).encode(), failure=failure))
        first = observe(dict(request, page=dict(after=cut['resume'], waitChange=True)))
        self.assertEqual(len(first['events']), 64)
        self.assertTrue(all('program' in event['activity'] and event['tab'] == src for event in first['events']))
        final = observe(first['next'])
        transfer, = final['events']
        self.assertEqual(transfer['tab'], src)
        self.assertEqual(transfer['activity']['transferred']['operation'], plan['request']['operation'])
        self.assertTrue(transfer['activity']['transferred']['retired'])
        self.assertEqual(final['next']['scope'], scope)
        streamed = self._feed('--after', cut['resume'], explain=True)
        for page in (first, final):
            self.assertEqual(self._line(streamed), {k: v for k, v in page.items() if k != 'next'})
        self.assertEqual(self._line(streamed), {'refused': 'retired'})
        self.assertNotEqual(streamed.wait(timeout=2), 0)
        self.assertEqual(streamed.stdout.read(), b'')
        received = self._line(dest_feed)
        self.assertEqual(received, self.events('--after', dest_cut['resume']))
        self.cli('resize', anchor, '102', '37')
        self.assertEqual(self._line(dest_feed), self.events('--after', received['resume']))
        for read in (final['next'], request):
            self.assertEqual(observe(read, 'retired'), {'refused': 'retired'})
        self.assertEqual(self.events('--after', final['resume'])['events'], [])
        self.assertEqual(self.cli('events', '--after', final['resume'], '--wait-change', failure='retired'), '')
        unknown = dict(request, scope=dict(tab=dict(instance=layout['instance'], id='f' * 32)))
        self.assertEqual(observe(unknown, 'Missing'), {'refused': 'missing'})
        absent = dict(unknown, page=dict(after=final['resume'].rsplit(':', 1)[0] + ':' + 'f' * 32, waitChange=True))
        self.assertEqual(observe(absent, 'Missing'), {'refused': 'missing'})

    def test_transfer_requires_writable_storage_before_dispatch(self):
        pane = self.cli('open', '--', '/bin/cat')
        self.cli('split', pane, 'below', '1', '--', '/bin/cat')
        rpc = self.connect(['events.subscribe', 'pane.transfer', 'pane.arrange'])
        cut = rpc(observe=dict(tab=None))['observation']
        layout = cut['layout']
        request = dict(operation=OP, instance=layout['instance'], layout=layout['revision'],
                       source=dict(tab=layout['tabs'][0]['id'], revision='2'), pane=pane,
                       retire=False, destination=dict(new=dict(tab='a' * 32)))
        (self.root / 'state/gentrix/layouts').chmod(0o750)
        self.assertEqual(rpc(transfer_pane=request), {'refused': 'storage_blocked'})
        self.assertEqual(rpc(observe=dict(tab=None))['observation'], cut)

    def test_file_creation_requires_negotiation_and_an_installed_review_client(self):
        root = self.root / 'saved'
        root.mkdir()
        review = json.loads(self.cli('project-review', root))
        project = self.cli('project-add', root, review['review'])
        owner = self.events()['snapshot']['layout']['instance']
        draft = dict(folder=None, name='one', text='private')
        request = dict(instance=owner, operation=OP, project=project, draft=draft)
        with self.assertRaises(EOFError):
            self.connect(['project.inspect'])(create_file=dict(request=request, review=None))
        rpc = self.connect(['files.create', 'run.inspect'])
        for token in [None, 'a' * 64]:
            self.assertEqual(rpc(create_file=dict(request=request, review=token)), {'refused': 'denied'})
        self.assertEqual(list(root.iterdir()), [])
        self.cli('inspect', OP, failure='Missing')
        guard = ['--instance', owner['boot'], owner['keeper']]
        data = json.dumps(draft).encode()
        plan = json.loads(self.cli('files-create-review', project, *guard, data=data))
        op = plan['operation']
        self.cli('files-create', project, op, plan['review'], *guard, data=data)
        for client in [self.connect(['run.inspect']), rpc]:
            self.assertEqual(client(inspect=dict(operation=op)), {'refused': 'unsupported'})
        self.assertEqual((root / 'one').read_text(), 'private')

    def test_project_repair_requires_negotiation_and_does_not_leak_paths_via_inspect(self):
        root = self.root / 'saved'
        root.mkdir()
        project = self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
        moved = root.rename(self.root / 'moved')
        owner = self.events()['snapshot']['layout']['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        args = dict(operation=OP, project=project, root=str(moved))
        with self.assertRaises(EOFError):
            self.connect(['project.inspect'])(review_relocation=args)
        rpc = self.connect(['project.relocate', 'run.inspect'])
        self.assertEqual(rpc(review_relocation=args), {'refused': 'denied'})
        plan = json.loads(self.cli('project-repair', 'review', project, moved, *guard))
        self.assertEqual(rpc(relocate_project=plan['request']), {'refused': 'denied'})
        op = plan['request']['operation']
        self.cli('inspect', op, failure='Missing')
        self.cli('project-repair', 'apply', plan['review'], *guard, data=json.dumps(plan['request']).encode())
        for client in [self.connect(['run.inspect', 'project.inspect']), rpc]:
            self.assertEqual(client(inspect=dict(operation=op)), {'refused': 'unsupported'})
        for required in [['operation.receipt'], ['operation.receipt', 'project.relocate', 'project.inspect']]:
            self.assertEqual(self.connect(required)(receipt=dict(operation=op)), {'refused': 'unsupported'})
        self.assertEqual(json.loads(self.cli('receipt', op, *guard))['outcome'], {'project_relocated': plan['request']})
        self.assertEqual(json.loads(self.cli('inspect', op))['project_relocated'], plan['request'])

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
        # A directory pin, even the correct one, cannot stand in for the
        # anchor's project binding during absence review or dispatch.
        folder = dict(launch=dict(launch, cwd=str(root), operation='4' * 32), origin='manual',
                      space=before['space'], layout=before['revision'], placement=placement,
                      project=None, directory=record['identity'])
        pinned = self.connect(['operation.finish', 'shell.directory', 'pane.split', 'shell.split_directory'])
        for check in (True, False):
            self.assertEqual(pinned(allocation=dict(request=folder, check=check)), {'refused': 'stale'})
        self.assertEqual(legacy(tabs={})['tabs']['layout'], before)
        self.assertEqual(json.loads(self.cli('address', pane))['project'], project)

    def test_managed_project_requires_catalog_pin_and_explicit_authorities(self):
        root = self.root / 'verified'
        root.mkdir()
        self.cli('project-add', root, json.loads(self.cli('project-review', root))['review'])
        record, = self.connect(['project.inspect'])(projects={})['projects']
        desk = json.loads(self.cli('tabs'))['layout']
        launch = dict(operation=OP, instance=desk['instance'], program='/bin/sh', args=[],
                      cwd=str(root), size=dict(cols=80, rows=24))
        request = dict(launch=launch, origin='manual', space=desk['space'], layout=desk['revision'],
                       project=record, placement=None, budget=dict(high=str(32 << 20), max=str(64 << 20), swap='0'))
        methods = ['operation.finish', 'project.open', 'run.managed', 'shell.managed', 'shell.managed_project']
        for missing in methods:
            for check in (True, False):
                rpc = self.connect([m for m in methods if m != missing])
                with self.assertRaises(EOFError):
                    rpc(allocation=dict(request=request, check=check))
        rpc = self.connect(methods + ['shell.directory', 'pane.split', 'shell.split_directory'])
        for check in (True, False):
            for altered in [dict(request, directory=record['identity']), dict(request, launch=dict(launch, cwd=str(self.root)))]:
                self.assertEqual(rpc(allocation=dict(request=altered, check=check)), {'refused': 'invalid'})
            changed = dict(request, project=dict(record, root=str(self.root)), launch=dict(launch, cwd=str(self.root)))
            self.assertEqual(rpc(allocation=dict(request=changed, check=check)), {'refused': 'stale'})
        self.assertEqual(rpc(allocation=dict(request=request, check=True)),
                         {'unreserved': dict(operation=OP, instance=desk['instance'])})
        self.cli('inspect', OP, failure='Missing')
        self.assertEqual(self.cli('list'), '[]')

        anchor = self.cli('project-open', record['id'], desk['space'])
        desk = json.loads(self.cli('tabs'))['layout']
        tab, = desk['tabs']
        self.assertEqual(anchor, tab['root']['pane'])
        request.update(layout=desk['revision'], placement=dict(tab=tab['id'], expected=tab['revision'],
                                                              anchor=tab['root'], side='below'))
        split = methods + ['pane.split', 'shell.managed_project_split']
        for missing in split:
            for check in (True, False):
                narrow = self.connect([m for m in split if m != missing])
                with self.assertRaises(EOFError):
                    narrow(allocation=dict(request=request, check=check))
        rpc = self.connect(split)
        self.assertEqual(rpc(allocation=dict(request=request, check=True)),
                         {'unreserved': dict(operation=OP, instance=desk['instance'])})
        self.cli('inspect', OP, failure='Missing')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], desk)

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

    def test_due_alarm_survives_no_node_without_rearming_recovered_group_members(self):
        panes = [self.cli('open', '--', '/bin/cat') for _ in range(3)]
        layout = json.loads(self.cli('tabs'))['layout']
        owner = layout['instance']
        a, b, c = [t['id'] for t in layout['tabs']]
        park = ('park-tabs', owner['boot'], owner['keeper'], layout['space'], layout['revision'],
                '1', '--operation', OP, c, '1', b, '1', a, '1')
        receipt = json.loads(self.cli(*park))
        hold = receipt['parked_tabs']['hold']
        self.cli('recover', b, '2', OP)
        self.cli('park', b, '3', 'unlimited')
        self.assertEqual(json.loads(self.cli(*park)), receipt)
        current = json.loads(self.cli('tabs'))['layout']
        snap = self.events()
        scoped = [self.events('--tab', tab)['resume'] for tab in (a, b, c)]
        status = [self.status(pane) for pane in panes]
        stop(self.node)
        clock = lambda: time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1_000_000
        remaining = int(hold['deadlineMs']) - clock()
        self.assertGreater(remaining, 0)
        time.sleep((remaining + 200) / 1000)
        offline_until = clock()
        self.node = self.service('gentrix-node')
        page = self.events('--after', snap['resume'], '--explain')
        first, second = page['events']
        self.assertEqual([first['tab'], second['tab']], [c, a])
        due = first['activity']['review_due']
        self.assertEqual(second['activity'], first['activity'])
        self.assertEqual((due['operation'], due['revision'], due['deadlineMs']), (OP, '2', hold['deadlineMs']))
        self.assertLessEqual(int(due['deadlineMs']), int(due['observedMs']))
        self.assertLessEqual(int(due['observedMs']), offline_until)
        self.assertEqual([self.events('--after', key)['events'] for key in scoped], [[second], [], [first]])
        legacy = self.connect(['events.subscribe'])
        self.assertEqual(legacy(events=dict(after=snap['snapshot']['cursor'], millis=0)), {'refused': 'unsupported'})
        for explanation in page['explanations']:
            self.assertIn('No signal', explanation['limit'])
            self.assertEqual(json.loads(self.cli('observe', data=json.dumps(explanation['receipt']).encode()))['outcome'], receipt)
            self.assertEqual(json.loads(self.cli(*shlex.split(explanation['inspect'])[1:])), receipt)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], current)
        self.assertEqual([self.status(pane) for pane in panes], status)
        self.assertEqual(set(json.loads(self.cli('parked'))['needsReview']), {a, c})
        self.assertEqual(json.loads(self.cli(*park)), receipt)
        self.assertEqual(self.events('--after', page['resume'])['events'], [])

    def test_quiet_follow_wakes_only_for_the_current_hold_and_leaves_close_wait_pending(self):
        pane = self.cli('open', '--', '/bin/cat')
        tab = json.loads(self.cli('address', pane))['tab']
        self.cli('park', tab, '1', '--operation', OP, '60')
        self.cli('recover', tab, '2', OP)
        before = self.events('--tab', tab)['resume']
        hold = json.loads(self.cli('park', tab, '3', '1'))['changed']['hold']
        after = self.events('--after', before)['resume']
        self.assertEqual(self.events('--after', after)['events'], [])
        proc = sp.Popen([BIN / 'gentrix', 'events', '--after', after, '--wait-change'],
                        env=self.env, cwd=self.root, stdout=sp.PIPE)
        self.addCleanup(stop, proc)
        closing = sp.Popen([BIN / 'gentrix', 'wait-close', tab, '2'], env=self.env, cwd=self.root,
                           stdout=sp.PIPE, stderr=sp.PIPE)
        self.addCleanup(stop, closing)
        page = self.events('--after', after, '--wait', '3000')
        out, _ = proc.communicate(timeout=3)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(out), page)
        event, = page['events']
        self.assertEqual(event['activity']['review_due']['operation'], hold['operation'])
        self.assertIsNone(closing.poll())
        self.cli('recover', tab, '4', hold['operation'])
        self.cli('send', pane, data=b'after-review\n')
        self.cli('wait-output', pane, '3', '--screen', 'after-review')
        out, err = closing.communicate(timeout=3)
        self.assertNotEqual(closing.returncode, 0)
        self.assertEqual(out, b'')
        self.assertIn(b'timed out', err)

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
        missing = self.cli('events', '--after', initial, '--explain', failure='Gap')
        self.assertEqual(json.loads(missing), {'refused': 'gap'})
        self.assertEqual(self.cli('events', '--after', initial, '--wait-change', '--explain', failure='Gap'), missing)
        self.assertEqual(self.cli('events', '--after', initial, '--follow', failure='Gap'), missing)
        page = dict(version=1, capability='events.subscribe', scope=dict(host=target['instance']),
                    page=dict(after=initial, waitMs=0))
        self.assertEqual(self.cli('observe', data=json.dumps(page).encode(), failure='Gap'), missing)
        change = dict(page, page=dict(after=initial, waitChange=True))
        self.assertEqual(self.cli('observe', data=json.dumps(change).encode(), failure='Gap'), missing)
        page['page']['after'] = first['resume']
        batch = json.loads(self.cli('observe', data=json.dumps(page).encode()))
        self.assertEqual(batch['events'][0]['sequence'], '67')
        self.assertEqual(batch['next']['page']['after'], batch['resume'])
        change['page']['after'] = first['resume']
        self.assertEqual(json.loads(self.cli('observe', data=json.dumps(change).encode())),
                         dict(batch, next=dict(change, page=dict(after=batch['resume'], waitChange=True))))
        second = self.events('--after', first['resume'], '--wait-change')
        self.assertEqual(second['events'][0]['sequence'], '67')
        self.assertEqual(self.events('--after', unrelated)['events'], [])
        current = self.events()['snapshot']
        self.assertEqual(current['cursor']['sequence'], '259')
        self.assertEqual(current['programs'][0]['size'], size)
        self.assertIsNone(self.status(pane)['grants']['writer']['owner'])

        # The first 64-event page cannot fit in one Linux pipe page. Let a
        # stalled reader fall behind, then drain only its intact page and Gap.
        stalled = self._feed('--after', first['resume'], pipesize=4096)
        self.assertTrue(select.select([stalled.stdout], [], [], 3)[0])
        for n in range(257):
            size = dict(cols=108 + n % 2, rows=29)
            self.assertEqual(rpc(resize=dict(view=view, generation=generation, size=size))['status']['size'], size)
        self.assertEqual(self._line(stalled), second)
        self.assertEqual(self._line(stalled), {'refused': 'gap'})
        self.assertNotEqual(stalled.wait(timeout=2), 0)
        self.assertEqual(stalled.stdout.read(), b'')


if __name__ == '__main__':
    unittest.main(verbosity=2)
