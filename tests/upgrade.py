"""Real previous host binaries and the current clients, never a simulated keeper."""
import json
import os
from pathlib import Path
import select
import socket
import subprocess as sp
import tempfile
import unittest

import runtime
from package import offline


class Upgrade(runtime.LocalDesk):
    current = runtime.BIN
    previous = runtime.BIN.parent / 'previous/target/debug'

    def install(self, source, name, alias=None):
        # Activate already-built, immutable siblings in a disposable slot.
        # Never overwrite an executable or relax the service inode checks.
        staged = self.bin / 'staged'
        os.link(source / name, staged)
        staged.replace(self.bin / (alias or name))

    def setUp(self):
        slot = tempfile.TemporaryDirectory(dir=self.current.parent)
        self.addCleanup(slot.cleanup)
        self.bin = Path(slot.name) / 'bin'
        self.bin.mkdir()
        (self.bin.parent / 'native').symlink_to(self.current.parent / 'native')
        for program in ('gentrix', 'gentrix-node', 'gentrix-keeper'):
            self.install(self.previous, program)
        self.install(self.previous, 'gentrix', 'previous-client')
        self.install(self.current, 'gentrix-qt-test')
        super().setUp()

    def test_old_keeper_across_node_upgrade_and_rollback(self):
        pane = self.cli('open', '--', '/bin/sh', '-c',
                        'echo older-history; i=0; while [ "$i" -lt 24 ]; do echo row; i=$((i+1)); done; '
                        'export PS1="gx-ready> "; exec /bin/sh -i')
        self.cli('wait-output', pane, '3', '--screen', 'gx-ready>')
        self.cli('send', pane, data=b'echo preserved')
        self.cli('wait-output', pane, '3', '--screen', 'echo preserved')
        initial = self.status(pane)
        self.install(self.current, 'gentrix')
        self.assertEqual(self.status(pane), initial)
        original = initial['target']['instance']
        old = json.loads(self.cli('health', '--components'))
        self.assertEqual(old['instance'], original)
        self.assertEqual((old['node'], old['keeper']), (None, None))
        old_gaps = {gap['capability'] for gap in old['negotiation']['missing']}
        self.assertTrue({'host.components', 'host.power', 'storage.capacity', 'host.capacity'} <= old_gaps)
        self.assertEqual(json.loads(self.cli('health', '--limits', failure='Unsupported')), {'refused': 'unsupported'})
        self.cli('receipt', runtime.OP, '--instance', original['boot'], original['keeper'], failure='Unsupported')
        self.assertEqual(json.loads(self.cli('wait', '--observe', 'operation:' + runtime.OP, '0', '--instance',
                                            original['boot'], original['keeper'], failure='Unsupported')), {'refused':'unsupported'})
        self.cli('recovery-find', 'pane:' + pane, '--instance', original['boot'], original['keeper'], failure='Unsupported')
        self.cli('terminal', pane, 'reset', failure='unavailable on this host')
        self.assertEqual(json.loads(self.cli('gents', 'adapter', failure='Unsupported')), {'refused': 'unsupported'})
        self.assertEqual(json.loads(self.cli('gents', 'session-links', '--instance', original['boot'], original['keeper'],
                                            failure='Unsupported')), {'refused': 'unsupported'})
        self.assertEqual(json.loads(self.cli('gents', 'runtime', failure='Unsupported')), {'refused': 'unsupported'})
        self.assertEqual(json.loads(self.cli('gents', 'search-linked', '--instance', original['boot'], original['keeper'],
                                            data=b'preserved', failure='Unsupported')), {'refused': 'unsupported'})
        runtime.stop(self.node)
        self.install(self.current, 'gentrix-node')
        self.node = self.service('gentrix-node')
        self.assertIsNone(self.keeper.poll())
        self.assertEqual(self.status(pane), initial)
        description = json.loads(self.cli('describe'))
        self.assertEqual(description['instance'], original)
        names = {item['capability'] for item in description['methods']}
        self.assertIn('terminal.key', names)
        self.assertNotIn('terminal.submit', names)
        self.assertNotIn('terminal.controls', names)
        self.assertNotIn('output.bells', names)
        self.assertEqual(self.cli('output-cursor', pane, '--bells', failure='Unsupported'), '')
        self.assertIn('parsed', json.loads(self.cli('output-cursor', pane)))
        old_controls = json.loads(self.cli('controls', pane, '--target', json.dumps(initial['target'])))
        self.assertIsNone(old_controls['modes'])
        self.assertEqual(old_controls['grants'], initial['grants'])
        self.assertEqual(old_controls['paste'], dict(pending=False, interrupted=None))
        self.cli('paste', pane, '--submit', '--generation', initial['grants']['writer']['generation'],
                 '--target', json.dumps(initial['target']), data=b'wrong', failure='unavailable on this host')
        self.assertEqual(self.status(pane), initial)
        self.assertIn('operation.pending', names)
        self.assertIn('operation.receipt', names)
        self.assertIn('layout.interrupted', names)
        self.assertIn('layout.earlier', names)
        self.assertIn('layout.find_task', names)
        self.assertIn('layout.find_target', names)
        self.assertIn('gents.adapter', names)
        self.assertEqual(json.loads(self.cli('gents', 'adapter', failure='NotConfigured')), {'refused': 'not_configured'})
        self.assertIn('gents.runtime', names)
        self.assertIn('gents.continuation', names)
        self.assertEqual(json.loads(self.cli('gents', 'runtime', failure='NotConfigured')), {'refused': 'not_configured'})
        self.assertIn('gents.requests', names)
        self.assertIn('gents.updates', names)
        self.assertIn('gents.link_check', names)
        self.assertIn('gents.session_links', names)
        self.assertIn('gents.origin', names)
        self.assertIn('gents.message', names)
        self.assertIn('gents.reply', names)
        self.assertIn('gents.usage', names)
        self.assertIn('gents.tools', names)
        self.assertIn('gents.queue', names)
        self.assertIn('gents.inbox', names)
        self.assertIn('gents.questions', names)
        self.assertIn('gents.question', names)
        self.assertIn('gents.question_state', names)
        self.assertIn('gents.reorder', names)
        self.assertNotIn('events.follow', names)
        self.assertNotIn('events.review_due', names)
        self.assertNotIn('program.reports', names)
        self.assertNotIn('program.timeline', names)
        for capability, args in [('program.evidence', []), ('program.screen_hint', ['--screen'])]:
            self.assertNotIn(capability, names)
            self.assertEqual(json.loads(self.cli('reports', pane, '--explain', *args, failure='Unsupported')),
                             {'refused': 'unsupported'})
        self.assertNotIn('program.reporter', names)
        self.assertNotIn('program.tab', names)
        self.assertNotIn('program.split', names)
        self.assertNotIn('program.script', names)
        old_layout = json.loads(self.cli('tabs'))['layout']
        tab, = old_layout['tabs']
        placement = dict(tab=tab['id'], expected=tab['revision'], anchor=initial['target'], side='right')
        source = dict(program='/bin/true', args=[], cwd=str(self.root))
        for request in [source, dict(source, placement=placement)]:
            self.assertEqual(json.loads(self.cli('program-review', old_layout['space'], old_layout['revision'], '--stdin',
                                                 '--instance', original['boot'], original['keeper'], failure='Unsupported',
                                                 data=json.dumps(request).encode())), {'refused': 'unsupported'})
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], old_layout)
        self.assertNotIn('program.report', names)
        self.assertEqual(json.loads(self.cli('reports', pane, '--reporter', failure='Unsupported')), {'refused': 'unsupported'})
        self.assertEqual(json.loads(self.cli('report', '--stdin', data=b'{}', failure='Unsupported')), {'refused': 'unsupported'})
        self.assertEqual(json.loads(self.cli('completed', failure='Unsupported')), {'refused': 'unsupported'})
        self.assertEqual(json.loads(self.cli('reports', pane, '--timeline', failure='Unsupported')), {'refused': 'unsupported'})
        self.assertNotIn('program.blocked', names)
        self.assertEqual(json.loads(self.cli('search-blocked', 'a' * 32, failure='Unsupported')), {'refused': 'unsupported'})
        self.assertEqual(json.loads(self.cli('search-blocked', '--open', failure='Unsupported')), {'refused': 'unsupported'})
        self.assertEqual(json.loads(self.cli('reports', pane, failure='Unsupported')), {'refused': 'unsupported'})
        page = json.loads(self.cli('events', '--after', original['keeper'] + ':0', '--wait-change'))
        self.assertEqual(page['events'][0]['activity']['opened']['program']['target'], initial['target'])
        feed = sp.Popen([self.bin / 'gentrix', 'events', '--after', original['keeper'] + ':0', '--follow'],
                        env=self.env, cwd=self.root, stdout=sp.PIPE, stderr=sp.DEVNULL)
        self.addCleanup(runtime.stop, feed)
        self.assertTrue(select.select([feed.stdout], [], [], 2)[0])
        self.assertEqual(json.loads(feed.stdout.readline()), page)
        feed.stdout.close()
        self.assertNotEqual(feed.wait(timeout=2), 0)
        operation = page['events'][0]['activity']['opened']['operation']
        self.assertEqual(json.loads(self.cli('receipt', operation, '--instance', original['boot'], original['keeper']))['outcome'],
                         {'opened': initial['target']})
        resumed = json.loads(self.cli('wait', '--observe', 'operation:' + operation, '0', '--exit',
                                      '--instance', original['boot'], original['keeper']))
        self.assertEqual(resumed, dict(until='exit', observed=False, target=initial['target'], exit=None, eof=False))
        selection = ['operation:' + operation, '--instance', original['boot'], original['keeper']]
        samples = json.loads(self.cli('describe', '--examples', *selection))['examples']
        self.assertIn('program.exit', samples)
        self.assertNotIn('events.subscribe', samples)
        refused = self.cli('wait-close', '--observe', '--pane', selection[0], '0', *selection[1:], failure='Unsupported')
        self.assertEqual(json.loads(refused), {'refused': 'unsupported'})
        self.assertIn('storage.footprint', names)
        self.assertIn('storage.capacity', names)
        self.assertFalse(json.loads(self.cli('footprint', '--capacity'))['capacity']['catalog']['readOnly'])
        self.assertGreater(json.loads(self.cli('footprint'))['footprint']['catalog']['files'], 0)
        self.assertEqual(json.loads(self.cli('pending')), {'pending': []})
        self.assertNotIn('terminal.maintain', names)
        self.assertNotIn('terminal.clear_prompt', names)
        self.assertNotIn('pane.marked', names)
        self.assertNotIn('pane.link', names)
        self.assertNotIn('pane.styled', names)
        self.assertNotIn('storage.temporary', names)
        self.assertNotIn('operation.finish', names)
        self.assertNotIn('shell.first_slot', names)
        self.assertNotIn('shell.directory', names)
        self.assertNotIn('shell.scratch', names)
        self.assertNotIn('project.promote', names)
        self.assertNotIn('run.scratch', names)
        self.assertEqual(json.loads(self.cli('search-folders', '--scratch', failure='Unsupported')), {'refused': 'unsupported'})
        self.assertNotIn('shell.split_directory', names)
        desk = json.loads(self.cli('tabs'))['layout']
        self.assertNotIn('shell.managed', names)
        self.assertNotIn('shell.managed_project', names)
        self.assertNotIn('shell.managed_project_split', names)
        self.cli('directory-review', desk['space'], '--managed', '64', '96', '0', '--project', '1' * 32,
                 failure='Unsupported')
        self.cli('directory-review', desk['space'], '--managed', '64', '96', '0', '--cwd', self.root,
                 failure='Unsupported')
        self.cli('directory-review', desk['space'], pane, 'above', '1', '--cwd', self.root,
                 failure='Unsupported')
        self.cli('desk', '--remember', '--cwd', self.root, failure='Unsupported')
        self.assertNotIn('tab.move_many', names)
        self.assertNotIn('tab.park_many', names)
        self.assertNotIn('pane.transfer', names)
        source = json.loads(self.cli('address', pane))['tab']
        live = json.loads(self.cli('describe', '--schema', 'observe'))
        for method, kind in [('tab.move_many', 'moveTabs'), ('tab.park_many', 'parkTabs')]:
            self.assertNotIn(method, json.dumps(live))
            selection = dict(kind=kind, tabs=[dict(tab=source, revision='1'), dict(tab='2'*32, revision='1')])
            if kind == 'moveTabs': selection['destination'] = '3'*32
            request = dict(version=1, capability=method, preview=selection,
                           scope=dict(space=dict(instance=original, id=desk['space'], layoutRevision=desk['revision'])))
            refusal = self.cli('observe', data=json.dumps(request).encode(), failure='Unsupported')
            self.assertEqual(json.loads(refusal), {'refused': 'unsupported'})
        self.assertNotIn('pane.arrange_group', names)
        self.assertNotIn('pane.arrange_group', json.dumps(live))
        for verb in ('arrange-review', 'arrange'):
            self.cli(verb, source, '1', 'group', pane, 'left', '2', failure='Unsupported')
        group = dict(version=1, capability='pane.arrange_group', scope=dict(tab=dict(instance=original, id=source)),
                     preview=dict(kind='placeGroup', pane=pane, side='left', fork='2', revision='1'))
        refused = self.cli('observe', data=json.dumps(group).encode(), failure='Unsupported')
        self.assertEqual(json.loads(refused), {'refused': 'unsupported'})
        self.assertNotIn('pane.arrange_history', names)
        self.cli('arrange-review', source, '1', 'undo', failure='Unsupported')
        self.cli('arrange', source, '1', 'redo', runtime.OP, failure='Unsupported')
        self.assertNotIn('run.stop', names)
        self.assertNotIn('pane.close', names)
        self.assertNotIn('run.emergency', names)
        self.cli('emergency-stop', source, '1', pane, failure='Unsupported')
        self.cli('close-pane', source, '1', pane, failure='Unsupported')
        self.cli('wait-close', '--pane', pane, '0', failure='Unsupported')
        refused = self.cli('wait-close', '--observe', '--pane', pane, '0', failure='Unsupported')
        self.assertEqual(json.loads(refused), {'refused': 'unsupported'})
        self.cli('stop', source, '1', pane, failure='Unsupported')
        self.cli('move-pane-review', source, '1', pane, 'new', failure='Unsupported')
        self.cli('move-pane', original['boot'], original['keeper'], '1', source, '1', pane,
                 'keep', 'new', '2' * 32, '--operation', runtime.OP, failure='Unsupported')
        # Do not implement a grouped move as a sequence of older mutations.
        pair = ['1' * 32, '1', '2' * 32, '1']
        self.cli('move-tabs-review', '3' * 32, *pair, failure='Unsupported')
        self.cli('move-tabs', original['boot'], original['keeper'], '4' * 32, '3' * 32, '3',
                 '--operation', runtime.OP, *pair, failure='Unsupported')
        self.cli('park-tabs-review', *pair, failure='Unsupported')
        self.cli('park-tabs', original['boot'], original['keeper'], '4' * 32, '3', '5m',
                 '--operation', runtime.OP, *pair, failure='Unsupported')
        self.cli('inspect', runtime.OP, failure='Missing')
        self.assertNotIn('temporaryCount', json.loads(self.cli('tabs')))
        self.cli('temporary', failure='Unsupported')
        self.cli('temporary-open', original['boot'], original['keeper'], 'damaged',
                 runtime.OP, 'Not available', failure='Unsupported')
        self.assertNotIn('viewport.title', names)
        self.assertNotIn('viewport.echo', names)
        self.assertNotIn('run.resources', names)
        self.assertNotIn('run.memory', names)
        self.assertNotIn('run.managed', names)
        self.assertNotIn('run.interruptions', names)
        self.assertNotIn('task.search_losses', names)
        self.assertNotIn('ownerUnavailable', json.loads(self.cli('search', pane))['results'][0])
        report = json.loads(self.cli('health', '--redacted'))
        self.assertEqual(report['programs'], 1)
        self.assertIn('host.components', names)
        self.assertNotIn('host.capacity', names)
        self.assertEqual(json.loads(self.cli('health', '--limits', failure='Unsupported')), {'refused': 'unsupported'})
        mixed = json.loads(self.cli('health', '--components'))
        self.assertEqual(mixed['instance'], original)
        self.assertEqual(mixed['node']['version'], report['nodeVersion'])
        self.assertEqual(report['nodeVersion'], report['clientVersion'])
        self.assertIsNone(mixed['keeper'])
        impact = json.loads(self.cli('health', '--impact'))
        self.assertIsNone(impact['temporary'])
        exposed, = impact['tasks']
        self.assertEqual(exposed['target'], initial['target'])
        self.assertIsNone(exposed['ownerUnavailable'])
        self.assertNotIn('keeperVersion', report)
        self.assertNotIn('negotiation', report)
        self.assertNotIn('host.power', json.dumps(report))
        self.assertEqual(mixed['negotiation']['negotiated'], len(names))
        gaps = mixed['negotiation']['missing']
        missing = [gap['capability'] for gap in gaps]
        self.assertEqual(missing, sorted(set(missing)))
        self.assertTrue(set(missing).isdisjoint(names))
        self.assertTrue({'host.power', 'run.memory', 'pane.close'} <= set(missing) < old_gaps)
        self.assertTrue(all(set(gap) == {'capability', 'effect'} and gap['effect'] for gap in gaps))
        self.assertNotIn('preserved', json.dumps(gaps))
        self.assertNotIn('ownerLosses', report)
        self.assertNotIn('interruptedOwnerLosses', report)
        self.cli('managed', '64', '96', '0', '--operation', runtime.OP, '--', '/bin/cat', failure='Unsupported')
        self.cli('inspect', runtime.OP, failure='Missing')
        self.assertNotIn('run.pressure', names)
        self.assertNotIn('pressure.follow', names)
        self.assertNotIn('host.power', names)
        self.assertEqual(json.loads(self.cli('power', failure='Unsupported')), {'refused': 'unsupported'})
        self.cli('power', 'never', '0', '--instance', original['boot'], original['keeper'], failure='Unsupported')
        self.assertNotIn('build.gate', names)
        self.assertNotIn('build.track', names)
        self.assertNotIn('build.pressure', names)
        self.cli('build-gate', failure='Unsupported')
        self.cli('pressure', '--alerts', '--instance', original['boot'], original['keeper'], failure='Unsupported')
        self.cli('pressure', '--instance', original['boot'], original['keeper'], failure='Unsupported')
        self.cli('pressure', pane, failure='Unsupported')
        self.cli('memory', '--instance', original['boot'], original['keeper'], failure='Unsupported')
        self.cli('memory', pane, failure='Unsupported')
        self.assertNotIn('pane.retention', names)
        self.assertNotIn('viewport.cache', names)
        self.assertNotIn('viewport.release', names)
        self.cli('release-cache', pane, initial['frame'], '0', '--target', json.dumps(initial['target']),
                 failure='Unsupported')
        self.assertNotIn('viewport.follow', names)
        self.assertNotIn('viewport.images', names)
        self.assertNotIn('viewport.image_notice', names)
        self.cli('cache', failure='Unsupported')
        self.cli('link', pane, initial['frame'], '0', '0', failure='Unsupported')
        task = json.loads(self.cli('address', pane))['task']
        pin = ('task:' + task, '--target', json.dumps(initial['target']))
        plain = json.loads(self.cli('evidence', *pin))
        optional = json.loads(self.cli('evidence', *pin, '--cells'))
        self.assertIn('echo preserved', optional['text'])
        if 'viewport.cells' not in names:
            self.assertNotIn('cells', optional)
        optional.pop('cells', None)
        self.assertEqual(optional, plain)
        examples = json.loads(self.cli('describe', '--examples', 'task:' + task, '--target', json.dumps(initial['target'])))
        self.assertEqual(examples['description'], description)
        self.assertIn('run.processes', examples['examples'])
        self.assertTrue({'pane.transfer', 'pane.retention', 'run.resources', 'run.folders', 'storage.temporary'}.isdisjoint(examples['examples']))
        self.assertNotIn('run.folders', json.dumps(live))
        self.cli('jobs', 'task:' + task, '--folders', '--target', json.dumps(initial['target']), failure='Unsupported')
        self.cli('retention', pane, failure='Unsupported')
        self.cli('jobs', pane, '--resources', failure='Unsupported')
        self.cli('resources', '--instance', original['boot'], original['keeper'], failure='Unsupported')
        legacy = json.loads(self.cli('jobs', pane))
        self.assertEqual(legacy['status']['target'], initial['target'])
        self.assertNotIn('sample', legacy)
        focused = json.loads(self.cli('jobs', pane, '--foreground'))
        self.assertEqual(focused['status']['target'], initial['target'])
        self.assertEqual([p['pid'] for p in focused['processes']], [initial['pid']])
        self.cli('capture', pane, '--command', failure='Unsupported')
        self.assertEqual(self.cli('capture', pane, '--command', '--format', 'html', failure='Unsupported'), '')
        self.assertEqual(self.cli('capture', pane, '--format', 'text'), self.cli('capture', pane))
        for mode in ('--command', '--output'):
            self.assertEqual(json.loads(self.cli('search-output', mode, data=b'preserved', failure='Unsupported')),
                             {'refused': 'unsupported'})
        for method in ('terminal.maintain', 'terminal.submit', 'pane.transfer', 'shell.directory', 'shell.split_directory', 'shell.first_slot', 'shell.managed',
                       'shell.managed_project', 'shell.managed_project_split', 'shell.scratch', 'run.scratch', 'project.promote',
                       'run.stop', 'pane.close', 'run.emergency', 'pane.retention', 'viewport.release', 'pane.arrange_history',
                       'pane.arrange_group', 'viewport.image_notice'):
            with socket.socket(socket.AF_UNIX) as sock:
                sock.settimeout(3)
                sock.connect(str(self.root / 'gentrix/gentrix-node.sock'))
                hello = dict(min=1, max=1, platform='linux', role='client', required=[method],
                             optional=[], limits=dict(control=4096, input=128, outstanding=1))
                body = json.dumps(hello).encode()
                sock.sendall(len(body).to_bytes(4, 'big') + body)
                with sock.makefile('rb') as reader:
                    size = int.from_bytes(reader.read(4), 'big')
                    self.assertEqual(json.loads(reader.read(size)), {'refused': 'unsupported'})
        for operation in ('clear', 'clear-above', 'purge', 'reset'):
            self.cli('terminal', pane, operation, failure='unavailable on this host')
        self.assertEqual(self.status(pane), initial)
        old = sp.check_output([self.bin / 'previous-client', 'capture', pane], cwd=self.root,
                              env=self.env, timeout=5, text=True)
        self.assertIn('echo preserved', old)
        ui = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            ui['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([self.bin / 'gentrix-qt-test', '--older-keeper', self.cli('address', pane), pane], cwd=self.root,
               env=ui, timeout=20, check=True)
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '2')
        self.assertIn('echo preserved-live', self.cli('capture', pane))
        runtime.stop(self.node)
        self.install(self.previous, 'gentrix-node')
        self.node = self.service('gentrix-node')
        current = self.status(pane)
        for key in ('pid', 'target', 'size'):
            self.assertEqual(current[key], initial[key])
        self.assertIsNone(json.loads(self.cli('storage'))['storage']['fault'])
        self.cli('pending', failure='Unsupported')
        self.cli('footprint', '--capacity', failure='Unsupported')
        self.cli('recovery-evidence', 'task:' + task, '1', '--target', json.dumps(initial['target']),
                 '--instance', original['boot'], original['keeper'], failure='Unsupported')
        self.cli('send', pane, data=b'-once >> proof')
        self.assertEqual(self.cli('key', pane, 'Enter', '--target', json.dumps(initial['target'])), '1')
        self.cli('send', pane, data=b'exit 19\n')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 19)
        self.assertEqual((self.root / 'proof').read_bytes(), b'preserved-live-once\n')


if __name__ == '__main__':
    offline()
    unittest.main(verbosity=2)
