"""Linux end-to-end tests through public binaries. Run after cargo build --locked."""
import json
import os
from pathlib import Path
import pty
import select
import socket
import subprocess as sp
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

BIN = Path(os.environ.get('GENTRIX_BIN', Path(__file__).resolve().parents[1] / 'target/debug')).resolve()
OP = '1' * 32


def stop(child):
    if child.poll() is None:
        child.kill()
    child.wait(timeout=5)
    if child.stdout:
        child.stdout.close()


def until(fd, expected):
    end = time.monotonic() + 5
    output = b''
    while expected not in output:
        if not select.select([fd], [], [], max(0, end - time.monotonic()))[0]:
            raise AssertionError((expected, output[-400:]))
        part = os.read(fd, 8192)
        if not part:
            raise AssertionError(('EOF', output))
        output += part
    return output


class LocalDesk(unittest.TestCase):
    bin = BIN

    def setUp(self):
        home = tempfile.TemporaryDirectory(prefix='gx-', dir='/tmp')
        self.addCleanup(home.cleanup)
        self.root = Path(home.name)
        self.env = dict(HOME=home.name, XDG_RUNTIME_DIR=home.name, XDG_STATE_HOME=home.name + '/state',
                        PATH='/usr/bin:/bin', SHELL='/bin/sh', LANG='C.UTF-8', PS1='gx-ready> ')
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')

    def private_mount_child(self, script):
        # All peers must see the same /proc for executable identity. Only
        # the non-root child may bind fixtures, never the calling namespace.
        namespaces = [os.readlink('/proc/self/ns/' + kind) for kind in ('mnt', 'user')]
        if 'GENTRIX_TEST_PARENT_NS' not in os.environ:
            sp.run(['unshare', '--map-current-user', '--mount', '--propagation', 'private', '--keep-caps',
                    '/usr/bin/python3', '-B', script, type(self).__name__ + '.' + self._testMethodName],
                   env=dict(os.environ, GENTRIX_TEST_PARENT_NS=json.dumps(namespaces)), check=True, timeout=45)
            return False
        for parent, child in zip(json.loads(os.environ['GENTRIX_TEST_PARENT_NS']), namespaces, strict=True):
            self.assertNotEqual(parent, child)
        self.assertNotEqual(os.getuid(), 0)
        return True

    def service(self, name):
        service = sp.Popen([self.bin / name], stdin=sp.DEVNULL, stdout=sp.PIPE, env=self.env,
                           cwd=self.root, start_new_session=True)
        self.addCleanup(stop, service)
        until(service.stdout.fileno(), f'{Path(name).name} ready'.encode())
        return service

    def cli(self, *args, data=b'', failure=None):
        result = sp.run([self.bin / 'gentrix', *args], input=data, capture_output=True, env=self.env,
                        cwd=self.root, timeout=10)
        if failure:
            self.assertNotEqual(result.returncode, 0, args)
            self.assertIn(failure, result.stderr.decode())
        else:
            self.assertEqual(result.returncode, 0, (args, result.stderr))
        return result.stdout.decode().rstrip()

    def status(self, pane):
        return next(s for s in json.loads(self.cli('list')) if s['target']['pane'] == pane)

    def scratch_source(self, parent):
        instance = json.loads(self.cli('tabs'))['layout']['instance']
        guard = ['--instance', instance['boot'], instance['keeper']]
        offer = json.loads(self.cli('scratch', 'review', parent, *guard))
        result = json.loads(self.cli('scratch', 'apply', offer['review'], *guard, data=json.dumps(offer['request']).encode()))
        self.assertEqual(result['state'], 'published')
        return ('--scratch', result['operation'], result['root'])

    def scratch_task(self, space, source):
        preview = json.loads(self.cli('directory-review', space, *source))
        owner = preview['instance']
        return json.loads(self.cli('allocate', owner['boot'], owner['keeper'], space, preview['layout'],
                                   *source, '--review', preview['review']))['target']['pane']

    def attach(self, pane, *flags, cleanup=None):
        return self.terminal('attach', pane, *flags, cleanup=cleanup)

    def terminal(self, *args, cleanup=None):
        cleanup = cleanup or self.addCleanup
        master, slave = pty.openpty()
        cleanup(os.close, master)
        try:
            process = sp.Popen([self.bin / 'gentrix', *args], cwd=self.root, env=self.env,
                               stdin=slave, stdout=slave, stderr=slave)
        finally:
            os.close(slave)
        cleanup(stop, process)
        return master, process


class Runtime(LocalDesk):
    def test_pinned_rescue_rejects_replacement_before_display_or_control(self):
        pane = self.cli('open', '--', '/bin/sh', '-c', 'read -r line; echo "confirmed $line"; exec cat')
        self.cli('send', pane, data=b'original')
        self.cli('wait-output', pane, '3', '--screen', 'original')
        prior = self.status(pane)
        task = 'task:' + json.loads(self.cli('address', pane))['task']
        stale = ('--target', json.dumps(dict(prior['target'], occupant='2')))
        for verb, flags in [('attach', []), ('attach', ['--read-only']), ('capture', []),
                            ('capture', ['--command']), ('capture', ['--output'])]:
            self.assertEqual(self.cli(verb, task, *flags, *stale, failure='Stale'), '')
        pin = ('--target', json.dumps(prior['target']))
        self.assertEqual(self.cli('capture', task, *pin), 'original')
        reader, mirror = self.attach(task, '--read-only', *pin)
        until(reader, b'original')
        os.write(reader, b'ignored\x1d')
        self.assertEqual(mirror.wait(timeout=4), 0)
        self.assertEqual(self.status(pane), prior)
        fd, ui = self.attach(task, *pin)
        until(fd, b'original')
        os.write(fd, b'-writer\r')
        until(fd, b'confirmed original-writer')
        os.write(fd, b'\x1d')
        self.assertEqual(ui.wait(timeout=4), 0)
        self.assertEqual(self.cli('capture', task, *pin), 'original-writer\nconfirmed original-writer')
        self.assertEqual(self.status(pane)['grants']['size'], prior['grants']['size'])

    def test_real_shell_handoff(self):
        pane = self.cli('open', '--operation', OP, '--', '/bin/sh', '-i')
        before = self.status(pane)
        writer, ui = self.attach(pane)
        until(writer, b'gx-ready>')
        os.write(writer, b'printf "%s %s\\n" "$$" mid')
        until(writer, b'mid')
        reader, mirror = self.attach(pane, '--read-only')
        until(reader, b'mid')
        os.write(reader, b'should-not-appear\x1d')
        self.assertEqual(mirror.wait(timeout=4), 0)
        self.cli('send', pane, data=b'wrong', failure='Busy')
        os.write(writer, b'\x1d')
        self.assertEqual(ui.wait(timeout=4), 0)
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('inspect', OP))['opened'], before['target'])
        self.assertEqual(self.status(pane)['pid'], before['pid'])
        self.assertEqual(self.cli('open', '--operation', OP, '--', '/bin/sh', '-i'), pane)
        self.cli('open', '--operation', OP, '--', '/bin/false', failure='Conflict')
        suffix = b'point >> receipt; stty size; exit 17\n'
        self.cli('resize', pane, '92', '25')
        self.assertEqual(int(self.cli('send', pane, data=suffix)), len(suffix))
        final = json.loads(self.cli('wait', pane, '3'))
        self.assertEqual((final['exit'], final['eof']), (17, True))
        self.assertIn('25 92', self.cli('capture', pane))
        self.assertEqual((self.root / 'receipt').read_text(), f"{before['pid']} midpoint\n")
        print(f"\nPTY {pane}: shell {before['pid']} completed one interrupted line; 25×92; exit 17")

    def test_concurrent_retry_and_cold_keeper(self):
        args = ('open', '--operation', OP, '--', '/bin/sh', '-c', 'echo private-cmd-73 >> count; exec cat')
        with ThreadPoolExecutor(4) as workers:
            procs = list(workers.map(lambda _: sp.run([BIN / 'gentrix', *args], env=self.env,
                cwd=self.root, capture_output=True, timeout=10), range(4)))
        for p in procs:
            if p.returncode:
                self.assertIn(b'Busy', p.stderr)
        receipts = {p.stdout.strip().decode() for p in procs if not p.returncode}
        self.assertEqual(len(receipts), 1)
        pane, = receipts
        self.assertEqual(len(json.loads(self.cli('list'))), 1)
        self.cli('send', pane, data=b'keep\n')
        fd, reader = self.attach(pane, '--read-only')
        until(fd, b'keep')
        os.write(fd, b'\x1d')
        self.assertEqual(reader.wait(timeout=4), 0)
        self.assertEqual((self.root / 'count').read_text(), 'private-cmd-73\n')
        self.cli('cancel', OP, failure='Conflict')
        self.cli('wait', pane, '0', failure='timed out')
        stop(self.node)
        stop(self.keeper)
        for path in (self.root / 'state').rglob('*'):
            if path.is_file():
                self.assertNotIn(b'private-cmd-73', path.read_bytes(), str(path))
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        self.cli('inspect', OP, failure='Stale')
        self.cli(*args, failure='Conflict')
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_disconnected_open_reply_uses_original_receipt(self):
        # Disconnect just after dispatch, without consuming the launch reply.
        # A pipe to the test is not inherited by the keeper. A child-owned
        # FIFO proves the new program actually ran, independent of the UI.
        fifo = self.root / 'started'
        os.mkfifo(fifo)
        fd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, fd)
        command = 'echo $$ >> arrivals; echo started > started; exec cat'
        with socket.socket(socket.AF_UNIX) as stream:
            stream.settimeout(5)
            stream.connect(str(self.root / 'gentrix/gentrix-node.sock'))

            def submit(record):
                payload = json.dumps(record).encode()
                stream.sendall(len(payload).to_bytes(4, 'big') + payload)

            submit(dict(min=1, max=1, platform='linux', role='client',
                        required=['run.open'], optional=[],
                        limits=dict(control=65536, input=1024, outstanding=1)))
            with stream.makefile('rb') as reader:
                welcome = json.loads(reader.read(int.from_bytes(reader.read(4), 'big')))['welcome']
                launch = dict(operation=OP, instance=welcome['instance'], program='/bin/sh',
                              args=['-c', command], cwd=str(self.root), size=dict(cols=80, rows=24))
                submit(dict(callId='1', action=dict(open=launch)))
        until(fd, b'started')
        stop(self.node)
        self.node = self.service('gentrix-node')
        pane = json.loads(self.cli('inspect', OP))['opened']['pane']
        self.assertEqual(self.cli('open', '--operation', OP, '--', '/bin/sh', '-c', command), pane)
        self.assertEqual((self.root / 'arrivals').read_text(), f"{self.status(pane)['pid']}\n")

    def test_task_reference_is_not_the_label_or_the_selected_pane(self):
        label = 'Private build Ω'
        directory = self.root / 'work tree'
        directory.mkdir()
        args = ('open', '--operation', OP, '--purpose', label, '--cwd', directory.name,
                '--', '/bin/sh', '-c', 'pwd; echo "$GENTRIX_TASK"; exec cat')
        pane = self.cli(*args)
        one = json.loads(self.cli('address', 'label:' + label))
        ref = 'task:' + one['task']
        self.assertEqual(one['target'], self.status(pane)['target'])
        self.assertNotIn(one['task'], (pane, one['target']['run'], OP))
        self.assertEqual(self.cli(*args), pane)
        self.cli('open', '--operation', OP, '--purpose', 'Other', *args[5:], failure='Conflict')
        sibling = self.cli('split', ref, 'right', '1', '--purpose', label, '--', '/bin/cat')
        self.cli('address', 'label:' + label, failure='Ambiguous')
        self.cli('address', 'label:Private', failure='Missing')
        self.cli('address', ref[:-1], failure='invalid TaskId')
        self.cli('send', 'label:' + label, data=b'wrong', failure='address first')
        with ThreadPoolExecutor(6) as workers:
            lookups = list(workers.map(lambda p: json.loads(self.cli('address', p)),
                                       [ref, sibling] * 6))
        for original, other in zip(lookups[::2], lookups[1::2]):
            self.assertEqual(original, dict(one, tabRevision='2'))
            self.assertEqual(other['target']['pane'], sibling)
            self.assertNotEqual(other['task'], one['task'])
        fd, reader = self.attach(ref, '--read-only')
        until(fd, ref.encode())
        os.write(fd, b'\x1d')
        self.assertEqual(reader.wait(timeout=4), 0)
        self.assertEqual(self.cli('capture', ref), f'{directory}\n{ref}')
        self.assertEqual(self.cli('capture', sibling), '')
        self.cli('park', one['tab'], '2', 'unlimited')
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertTrue(json.loads(self.cli('address', ref))['parked'])
        self.cli('send', ref, data=b'wrong', failure='Busy')
        stop(self.node)
        stop(self.keeper)
        for path in (self.root / 'state').rglob('*'):
            if path.is_file():
                self.assertNotIn(label.encode(), path.read_bytes())
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        self.cli('address', ref, failure='Missing')
        saved = json.loads(self.cli('saved'))['checkpoint']['layout']['tasks']
        self.assertIn(dict(task=one['task'], run=one['target']['run']), saved)

    def test_caller_scope_follows_the_linux_session_not_copied_environment_or_focus(self):
        self.cli('address', '--caller', failure='No calling Gentrix task')
        self.cli('describe', '--examples', '--caller', failure='No calling Gentrix task')
        dest = self.cli('space-new', 'Different place')
        other = self.cli('open', '--purpose', 'same', '--', '/bin/cat')
        foreign = json.loads(self.cli('address', other))
        for name in ('instructions', 'complete'):
            os.mkfifo(self.root / name, 0o600)
        gate, complete = [os.open(self.root / name, os.O_RDWR | os.O_NONBLOCK) for name in ('instructions', 'complete')]
        self.addCleanup(os.close, gate)
        self.addCleanup(os.close, complete)
        pane = self.cli('open', '--purpose', 'same', '--', '/usr/bin/python3', '-c', r'''
import json, os, signal, subprocess, sys
from pathlib import Path
signal.signal(signal.SIGHUP, signal.SIG_IGN)
with open('complete', 'wb', buffering=0) as done, open('instructions') as commands:
    for raw in commands:
        request = json.loads(raw)
        if request == 'leave leader':
            if os.fork(): os._exit(17)
            done.write(b'next')
            continue
        if request == 'done': break
        env = os.environ.copy()
        if 'task' in request: env['GENTRIX_TASK'] = request['task']
        result = subprocess.run([sys.argv[1], *request['args']], env=env, start_new_session=request.get('new', False),
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
        Path('reply').write_bytes(result.stdout)
        Path('error').write_bytes(result.stderr)
        done.write(b'fail' if result.returncode else b'pass')
''', BIN / 'gentrix')
        def send(instruction):
            os.write(gate, json.dumps(instruction).encode() + b'\n')
        def ask(*args, failure=None, **options):
            send(dict(args=args, **options))
            self.assertTrue(select.select([complete], [], [], 6)[0])
            outcome = os.read(complete, 4)
            error = (self.root / 'error').read_text()
            raw = (self.root / 'reply').read_text()
            self.assertEqual(outcome, b'fail' if failure else b'pass', error)
            if failure:
                self.assertIn(failure, error)
                self.assertNotIn(foreign['task'], raw)
            else:
                return json.loads(raw)
        original = json.loads(self.cli('address', pane))
        before = self.status(pane)
        target = original['target']
        owner = target['instance']
        guard = ['--instance', owner['boot'], owner['keeper']]
        self.assertEqual(ask('address', '--caller', '--target', json.dumps(target), *guard), original)
        ask('address', '--caller', '--target', json.dumps(foreign['target']), failure='Stale')
        ask('address', '--caller', *guard[:-1], '1'*32, failure='Stale')
        for args in [('address', '--caller'), ('describe', '--examples', '--caller')]:
            ask(*args, task='task:' + foreign['task'], failure='terminal session')
            ask(*args, new=True, failure='terminal session')
            ask(*args, task='label:same', failure='No calling Gentrix task')
        report = ask('describe', '--examples', '--caller', *guard)
        direct = self.cli('describe', '--examples', 'task:' + original['task'], '--target', json.dumps(target))
        self.assertEqual(report, json.loads(direct))
        request = report['examples']['task.resolve']['request']
        self.assertEqual(request['scope'], dict(task=dict(id=original['task'], target=target)))
        self.assertEqual(self.status(pane), before)
        self.env['GENTRIX_TASK'] = 'task:' + original['task']
        self.cli('address', '--caller', failure='terminal session')
        self.cli('send', '--caller', data=b'wrong', failure='invalid PaneId')
        self.env.pop('GENTRIX_TASK')
        layout = json.loads(self.cli('tabs'))['layout']
        self.cli('move', original['tab'], '1', original['space'], dest, layout['revision'])
        stop(self.node)
        self.node = self.service('gentrix-node')
        moved = dict(original, space=dest, tabRevision='2')
        self.assertEqual(ask('address', '--caller', *guard), moved)
        self.assertEqual(json.loads(self.cli('observe', data=json.dumps(request).encode())), moved)
        self.cli('park', original['tab'], '2', 'unlimited')
        self.assertEqual(ask('address', '--caller'), dict(moved, parked=True, tabRevision='3'))
        parked = ask('describe', '--examples', '--caller')
        self.assertFalse(parked['scope']['active'])
        self.assertEqual(parked['scope']['target'], target)
        self.assertEqual(self.status(pane)['grants'], before['grants'])
        self.assertEqual(self.cli('capture', other), '')
        send('leave leader')
        until(complete, b'next')
        leader = json.loads(self.cli('wait', pane, '3', '--exit'))
        self.assertEqual((leader['exit'], leader['eof']), (17, False))
        ask('address', '--caller', failure='terminal session')
        send('done')
        self.cli('wait', pane, '3')

    def test_session_leader_can_inspect_itself_but_cannot_become_its_own_capped_build(self):
        cli = BIN / 'gentrix'
        pane = self.cli('open', '--', cli, 'address', '--caller')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        self.assertEqual(json.loads(self.cli('capture', pane).replace('\n', '')), json.loads(self.cli('address', pane)))
        builder = self.cli('open', '--', cli, 'build', '64', '96', '0', '--', '/bin/touch', 'forbidden')
        self.assertNotEqual(json.loads(self.cli('wait', builder, '3'))['exit'], 0)
        self.assertIn('requires a child', self.cli('capture', builder))
        self.assertFalse((self.root / 'forbidden').exists())

    def test_explain_ambiguous_task_references_never_selects_or_falls_back_to_text(self):
        label = 'Private build Ω'
        group = self.cli('space-new', label)
        a = self.cli('open', '--purpose', label, '--', '/bin/cat')
        b = self.cli('split', a, 'right', '1', '--purpose', label, '--', '/bin/cat')
        c = self.cli('open', '--space', group, '--purpose', label, '--', '/bin/cat')
        address = json.loads(self.cli('address', c))
        self.cli('park', address['tab'], '1', 'unlimited')
        twin = self.cli('open', '--purpose', label.lower(), '--', '/bin/cat')
        missing = 'task:' + '0' * 32
        fake = self.cli('open', '--purpose', missing, '--', '/bin/cat')
        owner = address['target']['instance']
        guard = ('--instance', owner['boot'], owner['keeper'])
        before = self.cli('list'), self.cli('journal')
        def explain(key):
            raw = self.cli('address', '--explain', key, *guard)
            self.assertNotIn('private', raw.lower())
            self.assertNotIn('grants', raw)
            data = json.loads(raw)
            self.assertEqual(data['instance'], owner)
            self.assertEqual(data['revision'], json.loads(self.cli('tabs'))['layout']['revision'])
            return data['status'], data['candidates']
        status, matches = explain('label:' + label)
        self.assertEqual(status, 'ambiguous')
        def private(value, **options):
            return self.cli('address', '--explain', '--stdin', *guard, data=value, **options)
        report = private(('label:' + label).encode())
        self.assertNotIn(label, report)
        self.assertEqual(json.loads(report)['candidates'], matches)
        self.assertEqual(json.loads(private(('pane:' + b).encode()))['candidates'], [matches[1]])
        for invalid in (b'', b'label:Private\n', b'label:Private\0', b'x' * 4097):
            private(invalid, failure='literal UTF-8')
        private(b'label:\xff', failure='Expected UTF-8')
        private(b'label:' + b'x' * 257, failure='Invalid')
        self.assertEqual([(r['target']['pane'], r['state']) for r in matches], [(a, 'open'), (b, 'open'), (c, 'parked')])
        self.assertEqual(self.cli('address', 'label:' + label, failure='Ambiguous; inspect exact candidates'), '')
        for row in matches:
            ref = 'task:' + row['task']
            exact = json.loads(self.cli('address', ref, '--target', json.dumps(row['target']), *guard))
            self.assertEqual(row, {**{k:exact[k] for k in ('task', 'target', 'tab', 'space', 'tabRevision')},
                                   'state':'parked' if exact['parked'] else 'open'})
            self.assertEqual(explain(ref), ('unique', [row]))
            self.assertIn(row, explain('task:' + row['task'][:16].upper())[1])
            for field in ('pane', 'run'):
                self.assertEqual(explain(field + ':' + row['target'][field].upper()), ('unique', [row]))
                self.assertIn(row, explain(field + ':' + row['target'][field][:1])[1])
        self.assertEqual(explain('tab:' + matches[0]['tab']), ('ambiguous', matches[:2]))
        self.assertEqual(explain('space:' + group), ('unique', matches[2:]))
        self.assertEqual(explain('pane:' + matches[0]['task']), ('missing', []))
        self.assertEqual(explain('label:' + label.lower())[1][0]['target']['pane'], twin)
        self.assertEqual(explain('label:Private'), ('missing', []))
        self.assertEqual(explain(missing), ('missing', []))
        self.assertEqual(explain('label:' + missing)[1][0]['target']['pane'], fake)
        for field in ('task', 'pane', 'run', 'tab', 'space', 'project'):
            for invalid in ('', '1' * 33, 'zz', '0x5', 'a '):
                self.cli('address', '--explain', field + ':' + invalid, failure='hexadecimal')
        self.cli('address', '--explain', 'label: ', failure='Invalid')
        self.cli('address', '--explain', 'label:' + label, *guard[:-1], 'f' * 32, failure='Stale')
        self.cli('address', a, *guard[:-1], 'f' * 32, failure='Stale')
        self.assertEqual((self.cli('list'), self.cli('journal')), before)

    def test_ambiguous_short_task_id_is_only_a_list_of_exact_choices(self):
        # Seventeen tasks guarantee a shared first hex digit.
        buckets = {}
        for _ in range(17):
            pane = self.cli('open', '--', '/bin/cat')
            task = json.loads(self.cli('address', pane))['task']
            buckets.setdefault(task[0], []).append((task, pane))
        digit, matches = next((k, group) for k, group in buckets.items() if len(group) > 1)
        key = 'task:' + digit
        self.cli('address', key, failure='invalid TaskId')
        self.cli('send', key, data=b'wrong', failure='invalid TaskId')
        report = json.loads(self.cli('address', '--explain', key))
        self.assertEqual(report['status'], 'ambiguous')
        self.assertEqual([(r['task'], r['target']['pane']) for r in report['candidates']], matches)
        for _, pane in matches:
            self.assertEqual(self.cli('capture', pane), '')

    def test_launch_limits_and_failed_first_use(self):
        for invalid in ('', ' ', 'p\nq', 'a' * 257):
            self.cli('open', '--purpose', invalid, failure='Invalid')
        self.cli('open', '--cwd', 'nonexistent', '--', '/bin/sh', failure='LaunchFailed')
        self.assertEqual(json.loads(self.cli('desk'))['layout']['tabs'], [])
        longest = 'é' * 128
        pane = self.cli('open', '--purpose', longest, '--', '/bin/true')
        self.assertEqual(json.loads(self.cli('address', 'label:' + longest))['target']['pane'], pane)

    def test_terminal_review_preserves_the_unsubmitted_shell_draft(self):
        pane = self.cli('open', '--', '/bin/sh', '-c',
                        'echo prior-output; export PS1="\x1b]133;A\x07gx-ready> \x1b]133;B\x07"; exec /bin/sh -i')
        self.cli('wait-output', pane, '3', '--screen', 'gx-ready>')
        self.cli('send', pane, data=b'echo keep')
        self.cli('wait-output', pane, '3', '--screen', 'echo keep')
        initial = self.status(pane)
        self.cli('terminal', pane, 'reset', data=f'reset {pane}\n'.encode(), failure='interactive')

        def review(operation, confirm=True, race=False):
            master, slave = pty.openpty()
            self.addCleanup(os.close, master)
            child = sp.Popen([BIN / 'gentrix', 'terminal', pane, operation], stdin=slave, stderr=slave,
                             stdout=sp.PIPE, env=self.env, cwd=self.root)
            self.addCleanup(stop, child)
            os.close(slave)
            prompt = until(master, b'[Cancel]: ')
            self.assertIn(f'{operation} {pane}'.encode(), prompt)
            self.assertNotIn(b'echo keep', prompt)
            if race:
                self.cli('send', pane, data=b'-')
                self.cli('wait-output', pane, '3', '--screen', 'keep-')
            os.write(master, f'{operation} {pane}\n'.encode() if confirm else b'\n')
            out = child.communicate(timeout=5)[0]
            if not confirm or race:
                self.assertNotEqual(child.returncode, 0)
                self.assertEqual(out, b'')
            else:
                self.assertEqual(child.returncode, 0)
                self.assertEqual(json.loads(out)['target'], initial['target'])

        review('reset', confirm=False)
        self.assertEqual(self.status(pane), initial)
        review('clear-above', race=True)
        self.assertIn('keep-', self.cli('capture', pane))
        self.assertIn('prior-output', self.cli('capture', pane))
        review('clear-above')
        self.assertEqual(self.cli('capture', pane), '\ngx-ready> echo keep-')
        self.assertNotIn('prior-output', self.cli('history', pane))
        review('clear')
        self.assertEqual(self.cli('capture', pane), '')
        self.assertIn('keep-', self.cli('history', pane))
        review('purge')
        self.assertNotIn('keep-', self.cli('history', pane))
        review('reset')
        self.assertEqual(self.status(pane)['pid'], initial['pid'])
        self.cli('send', pane, data=b'draft > result\nexit 13\n')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 13)
        self.assertEqual((self.root / 'result').read_bytes(), b'keep-draft\n')

    def test_initial_display_precedes_exec_and_survives_reflow(self):
        code = r'''
import fcntl, os, struct, termios, tty
tty.setraw(0)
def verify(cols, rows):
    width, height = cols*9, rows*17
    size = struct.unpack('HHHH', fcntl.ioctl(0, termios.TIOCGWINSZ, bytes(8)))
    assert size == (rows, cols, width, height), size
    os.write(1, b'\x1b[14t\x1b[16t\x1b[18t')
    expected = f'\x1b[4;{height};{width}t\x1b[6;17;9t\x1b[8;{rows};{cols}t'.encode()
    data = b''
    while len(data) < len(expected):
        data += os.read(0, 128)
    assert data == expected, data
verify(107, 39)
os.write(1, b'ready')
assert os.read(0, 1) == b'!'
verify(133, 41)
os.write(1, b' reflowed')
'''
        args = ('open', '--operation', OP, '--grid', '107x39', '--cell-pixels', '9x17',
                '--', '/usr/bin/python3', '-c', code)
        pane = self.cli(*args)
        initial = self.status(pane)
        self.assertEqual(initial['size'], dict(cols=107, rows=39))
        self.assertEqual(initial['grants'], {k: dict(owner=None, generation='0') for k in ('writer', 'size')})
        fd, reader = self.attach(pane, '--read-only')
        until(fd, b'ready')
        os.write(fd, b'\x1d')
        self.assertEqual(reader.wait(timeout=4), 0)
        self.assertEqual(self.status(pane)['grants'], initial['grants'])
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(self.cli(*args), pane)
        self.cli(*args[:6], '8x17', *args[7:], failure='Conflict')
        self.cli(*args[:4], '80x24', *args[5:], failure='Conflict')
        self.cli('resize', pane, '133', '41')
        resized = self.status(pane)
        self.assertEqual(resized['grants']['writer'], initial['grants']['writer'])
        self.assertEqual(resized['grants']['size'], dict(owner=None, generation='1'))
        self.assertEqual(resized['pid'], initial['pid'])
        self.assertEqual(self.cli(*args), pane)
        self.assertEqual(self.status(pane)['size'], dict(cols=133, rows=41))
        self.cli('send', pane, data=b'!')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        self.assertEqual(self.cli('capture', pane), 'ready reflowed')

    def test_display_limits_and_split_isolation(self):
        for flag, values in (
            ('--grid', ['0x10', '1x0', '513x1', '1x257', '240x201', '80x', '-1x9', '2x2x2']),
            ('--cell-pixels', ['0x1', '1x0', '820x10', '10x2731', '65536x1']),
        ):
            for value in values:
                self.cli('open', flag, value, '--', '/bin/touch', 'started', failure='Invalid')
            self.cli('open', flag, '10x10', flag, '10x10', failure='DISPLAY')
        self.assertFalse((self.root / 'started').exists())
        self.assertEqual(json.loads(self.cli('list')), [])
        base = self.cli('open', '--', '/bin/cat')
        sibling = self.cli('split', base, 'below', '1', '--cell-pixels', '257x257',
                           '--grid', '255x10', '--', '/bin/sh', '-c', 'stty size; exec cat')
        self.assertEqual(self.status(base)['size'], dict(cols=80, rows=24))
        state = self.status(sibling)
        self.assertEqual(state['size'], dict(cols=255, rows=10))
        self.cli('resize', sibling, '256', '10', failure='Invalid')
        self.cli('resize', sibling, '1', '256', failure='Invalid')
        self.assertEqual(self.status(sibling)['size'], state['size'])
        self.cli('send', sibling, data=b'\x04')
        self.assertEqual(json.loads(self.cli('wait', sibling, '3'))['exit'], 0)
        self.assertEqual(self.cli('capture', sibling), '10 255')
        for cols, rows in [(1, 1), (512, 1), (1, 256), (240, 200)]:
            pane = self.cli('open', '--grid', f'{cols}x{rows}', '--', '/bin/true')
            self.assertEqual(json.loads(self.cli('wait', pane, '3'))['size'], dict(cols=cols, rows=rows))

    def test_distinct_jobs_and_independent_window_size(self):
        a = self.cli('open', '--', '/bin/cat')
        b = self.cli('open', '--', '/bin/cat')
        left, writer = self.attach(a)
        until(left, b'\x1b[?1049h')
        self.cli('resize', b, '121', '40')
        self.cli('resize', a, '96', '30')
        self.assertEqual(self.status(b)['size'], {'cols': 121, 'rows': 40})
        self.assertEqual(self.status(a)['size'], {'cols': 96, 'rows': 30})
        os.write(left, b'only-left\n')
        until(left, b'only-left')
        right, reader = self.attach(b, '--read-only')
        until(right, b'\x1b[?1049h')
        self.cli('send', b, data=b'only-right\n')
        until(right, b'only-right')
        self.assertNotIn('only-left', self.cli('capture', b))
        self.assertNotIn('only-right', self.cli('capture', a))
        for fd, client in [(left, writer), (right, reader)]:
            os.write(fd, b'\x1d')
            self.assertEqual(client.wait(timeout=4), 0)

    def test_capture_clips_at_guest_cells_and_keeps_exact_line_breaks(self):
        pane = self.cli('open', '--grid', '12x6', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, 'first\r\n\r\n𐐀e\u0301界  LAST\r\nprivate\x1b[3;7H'.encode())
assert os.read(0, 1) == b'h'
os.write(1, b'\x1b[?25lhidden')
assert os.read(0, 1) == b'c'
os.write(1, b'\x1b[2J\x1b[H\x1b[?25h')
''')
        self.cli('wait-output', pane, '3', '--screen', 'private')
        status = self.status(pane)
        pin = ('--target', json.dumps(status['target']))
        frame = ('--frame', status['frame'], *pin)
        def capture(*args):
            return sp.check_output([self.bin / 'gentrix', 'capture', pane, *args], env=self.env,
                                   cwd=self.root, timeout=4).decode()
        self.assertEqual(capture('--before-cursor', *frame), 'first\n\n𐐀e\u0301界  ')
        self.assertEqual(capture('--before-cursor', '--logical', '--trim-tail', *frame), 'first\n\n𐐀e\u0301界  ')
        screen = 'first\n\n𐐀e\u0301界  LAST\nprivate\n'
        self.assertEqual(capture(*frame), screen + '\n\n')
        self.assertEqual(capture('--logical', '--trim-tail', *frame), screen)
        self.assertEqual(capture('--no-final-newline', *frame), screen + '\n')
        self.assertEqual(capture('--trim-tail', '--no-final-newline', '--format', 'ansi', *frame), screen[:-1])
        self.assertEqual(capture('--before-cursor', '--format', 'ansi', *frame), 'first\n\n𐐀e\u0301界  ')
        for bad in (['--format', 'raw'], ['--format', 'html', '--format', 'ansi'],
                    ['--before-cursor', '--no-final-newline'], ['--command', '--no-final-newline']):
            self.assertEqual(self.cli('capture', pane, *bad, failure='Gentrix ·'), '')
        for bad in (['--logical', '--logical'], ['--recent', '1', '--before-cursor'], ['--command', '--trim-tail']):
            self.assertEqual(self.cli('capture', pane, *bad, failure='Gentrix ·'), '')
        for n in ('0', '65'):
            self.assertEqual(self.cli('capture', pane, '--recent', n, failure='1..64'), '')
        self.assertEqual(self.cli('capture', pane, '--frame', status['frame'], failure='requires --target'), '')
        stale = json.dumps(dict(status['target'], occupant='2'))
        self.assertEqual(self.cli('capture', pane, '--before-cursor', '--target', stale, failure='Stale'), '')
        self.assertEqual(self.status(pane)['grants'], status['grants'])
        self.cli('send', pane, data=b'h')
        self.cli('wait-output', pane, '3', '--screen', 'hidden')
        self.assertEqual(self.cli('capture', pane, '--before-cursor', *pin, failure='cursor hidden'), '')
        self.assertEqual(self.cli('capture', pane, *frame, failure='Gap'), '')
        self.cli('send', pane, data=b'c')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        self.assertEqual(capture('--logical'), '\n' * 6)
        self.assertEqual(capture('--trim-tail'), '')
        self.assertEqual(capture('--no-final-newline', '--format', 'ansi'), '\n' * 5)
        self.assertEqual(capture('--trim-tail', '--format', 'ansi'), '')
        self.assertEqual(capture('--before-cursor'), '')

    def test_history_windows_gap_and_stalled_terminal(self):
        # Hold the TUI's outer output. Its own PTY fills; the child must still
        # reach its last line, and another connection must get a coherent cut.
        os.mkfifo(self.root / 'go')
        pane = self.cli('open', '--', '/bin/sh', '-c',
                        'read start < go; seq 1 18000; echo drained > receipt; exec cat')
        fd, _ = self.attach(pane, '--read-only')
        until(fd, b'\x1b[?1049h')
        with (self.root / 'go').open('w') as go:
            go.write('start\n')
        deadline = time.monotonic() + 5
        while '18000' not in self.cli('capture', pane):
            if time.monotonic() >= deadline:
                self.fail('the stalled reader blocked the producer')
        self.assertEqual((self.root / 'receipt').read_text(), 'drained\n')
        page = json.loads(self.cli('history', pane))['history']
        self.assertTrue(page['gap'])
        self.assertLess(page['retained'], 18000)
        self.assertEqual(len(page['rows']), 64)
        # 18000 is followed by a blank cursor row. Rows 17913..17977
        # straddle the last 64 retained rows and the first live row.
        scope = json.loads(self.cli('wait-output', pane, '0', '--recent', '64', '17914', '--line'))
        self.assertTrue(scope['historyGap'])
        self.assertEqual(scope['historyRows'], 64)
        self.cli('wait-output', pane, '0', '--recent', '64', '17913', '--line', failure='timed out')
        scan = json.loads(self.cli('search-output', '--recent', '64', data=b'17914'))
        self.assertEqual(scan['historyGaps'], 1)
        self.assertTrue(scan['results'][0]['historyGap'])
        self.assertEqual(scan['results'][0]['start'], {'row': -64, 'column': 0})
        self.assertFalse(json.loads(self.cli('search-output', '--recent', '64', data=b'17913'))['results'])
        first = int(page['rows'][0]['text'])
        frame = page['frame']
        task = 'task:' + json.loads(self.cli('address', pane))['task']
        pin = ('--target', json.dumps(self.status(pane)['target']))
        retained = json.loads(self.cli('evidence', task, *pin))
        self.assertEqual((retained['frame'], retained['retained'], retained['historyGap']),
                         (frame, page['retained'], True))
        facts = json.loads(self.cli('retention', task, *pin))
        self.assertEqual((facts['frame'], facts['historyRows'], facts['historyGap']), (frame, page['retained'], True))
        full = sp.run([self.bin / 'gentrix', 'capture', task, '--recent', '64', '--trim-tail', '--frame', frame, *pin],
                      cwd=self.root, env=self.env, capture_output=True, check=True, timeout=5)
        self.assertIn(b'History gap', full.stderr)
        self.assertIn(f'Earlier retained rows outside --recent: {page["retained"] - 64}'.encode(), full.stderr)
        self.assertEqual(full.stdout, b''.join(f'{n}\n'.encode() for n in range(17914, 18001)))
        self.assertFalse(retained['eof'])
        self.assertIsNone(retained['exit'])
        self.assertNotIn(str(first) + '\n', retained['text'].splitlines(keepends=True))
        next_page = json.loads(self.cli('history', pane, frame, '64', '1'))['history']
        self.assertEqual(next_page['rows'], [{'text': str(first + 64), 'wrapped': False}])
        for count in ('0', '65'):
            self.cli('history', pane, frame, '0', count, failure='Invalid')
        self.cli('resize', pane, '100', '35')
        self.cli('history', pane, frame, '64', '1', failure='Gap')
        self.cli('history', task, frame, '64', '1', *pin, failure='Gap')
        self.assertEqual(self.cli('capture', task, '--recent', '64', '--frame', frame, *pin, failure='Gap'), '')

    def test_launch_wait_distinguishes_exec_failure_deadline_and_child_status(self):
        def launch(status, *args):
            proc = sp.run([self.bin / 'gentrix', *args], cwd=self.root, env=self.env, capture_output=True, timeout=5)
            self.assertEqual(proc.returncode, status, proc.stderr)
            opened, observed = map(json.loads, proc.stdout.splitlines())
            self.assertEqual(opened['opened'], observed['target'])
            self.assertIn(f"operation {opened['operation']}".encode(), proc.stderr)
            self.assertEqual(observed['until'], 'exit')
            return observed

        for flags in (['--wait'], ['--wait', '-1'], ['--wait', '4294967296'], ['--wait', '1', '--wait', '2']):
            self.assertEqual(self.cli('open', '--operation', OP, *flags, '--', '/bin/true', failure='Gentrix'), '')
        self.assertEqual(self.cli('list'), '[]')
        self.assertEqual(self.cli('open', '--operation', OP, '--wait', '4', '--', '/nonexistent/gentrix-test', failure='LaunchFailed'), '')
        self.cli('inspect', OP, failure='LaunchFailed')
        space = self.cli('space-new', 'Wait')
        held = launch(124, 'open', '--space', space, '--wait', '0', '--', '/bin/sh', '-c', 'read value; exit 17')
        pane = held['target']['pane']
        self.assertEqual((held['observed'], held['exit'], held['eof']), (False, None, False))
        self.assertEqual(json.loads(self.cli('address', pane))['space'], space)
        before = self.status(pane)
        for code in (0, 1, 124, 127, 143, 255):
            result = launch(code, 'open', '--wait', '3', '--', '/bin/sh', '-c',
                            'test "$1" = --wait || exit 13; exit "$2"', 'guest', '--wait', str(code))
            self.assertEqual((result['observed'], result['exit']), (True, code))
        killed = launch(143, 'split', pane, 'right', '1', '--wait', '3', '--', '/bin/sh', '-c', 'kill -TERM $$')
        self.assertEqual((killed['observed'], killed['exit']), (True, -15))
        self.assertNotEqual(killed['target'], held['target'])
        self.assertEqual(self.status(pane), before)
        self.cli('send', pane, data=b'finish\n')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 17)

    def test_launch_wait_flushes_before_exit_and_does_not_wait_for_descendants(self):
        os.mkfifo(self.root / 'drain')
        gate = os.open(self.root / 'drain', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, gate)
        code = r'''
import os, signal, select
signal.signal(signal.SIGHUP, signal.SIG_IGN)
print('private-ready', flush=True)
assert input() == 'release'
if os.fork(): os._exit(23)
with open('drain') as gate:
    print('still-open', flush=True)
    select.select([gate], [], [], 15)
'''
        args = ['open', '--operation', OP, '--wait', '8', '--', '/usr/bin/python3', '-c', code]
        proc = sp.Popen([self.bin / 'gentrix', *args], env=self.env, cwd=self.root, stdout=sp.PIPE, stderr=sp.DEVNULL)
        self.addCleanup(stop, proc)
        self.assertTrue(select.select([proc.stdout], [], [], 3)[0])
        opened = json.loads(proc.stdout.readline())
        self.assertEqual(opened['operation'], OP)
        target = opened['opened']
        pane = target['pane']
        self.assertEqual(json.loads(self.cli('inspect', OP))['opened'], target)
        self.cli('wait-output', pane, '3', '--screen', 'private-ready')
        self.assertIsNone(proc.poll())
        self.assertEqual(self.status(pane)['grants'], {k: dict(owner=None, generation='0') for k in ('writer', 'size')})
        self.cli('send', pane, data=b'release\n')
        final = json.loads(proc.communicate(timeout=3)[0])
        self.assertEqual(proc.returncode, 23)
        self.assertEqual(final, dict(target=target, observed=True, until='exit', exit=23, eof=False))
        self.cli('wait-output', pane, '3', '--screen', 'still-open')
        owner = target['instance']
        for ref in [pane, 'operation:' + OP, 'task:' + json.loads(self.cli('address', pane))['task']]:
            check = sp.run([self.bin / 'gentrix', 'wait', '--status', ref, '0', '--instance', owner['boot'], owner['keeper']],
                           cwd=self.root, env=self.env, capture_output=True, timeout=3)
            self.assertEqual(check.returncode, 124, check.stderr)
            self.assertEqual(json.loads(check.stdout), dict(final, until='drain', observed=False))
        replay = sp.run([self.bin / 'gentrix', *args[:4], '0', *args[5:]], cwd=self.root, env=self.env, capture_output=True, timeout=4)
        self.assertEqual(replay.returncode, 23, replay.stderr)
        self.assertEqual(list(map(json.loads, replay.stdout.splitlines())), [opened, final])
        self.assertEqual(len(json.loads(self.cli('list'))), 1)
        os.write(gate, b'drain')
        self.assertTrue(json.loads(self.cli('wait', pane, '3'))['eof'])

    def test_launch_wait_disconnect_keeps_one_exact_running_job(self):
        args = ['open', '--operation', OP, '--wait', '30', '--', '/bin/sh', '-c', 'echo $$ >> arrivals; echo ready; exec cat']
        for lose_node in (False, True):
            reader = sp.Popen([self.bin / 'gentrix', *args], env=self.env, cwd=self.root, stdout=sp.PIPE, stderr=sp.DEVNULL)
            self.addCleanup(stop, reader)
            self.assertTrue(select.select([reader.stdout], [], [], 3)[0])
            opened = json.loads(reader.stdout.readline())
            target = opened['opened']
            if lose_node:
                stop(self.node)
                self.assertEqual(reader.communicate(timeout=3)[0], b'')
                self.node = self.service('gentrix-node')
            else:
                reader.stdout.close()
                reader.wait(timeout=3)
            self.assertNotEqual(reader.returncode, 0)
            self.assertEqual(json.loads(self.cli('inspect', OP))['opened'], target)
            pane = target['pane']
            self.cli('wait-output', pane, '3', '--screen', 'ready')
            self.cli('send', pane, data=b'alive\n')
            self.cli('wait-output', pane, '3', '--screen', 'alive')
            job, = json.loads(self.cli('list'))
            self.assertEqual(job['target'], target)
            self.assertIsNone(job['exit'])
            self.assertEqual((self.root / 'arrivals').read_text(), f"{job['pid']}\n")

    def test_early_exit_and_exec_error_are_different(self):
        self.cli('open', '--operation', OP, '--', '/nonexistent/gentrix-test', failure='LaunchFailed')
        self.cli('inspect', OP, failure='LaunchFailed')
        pane = self.cli('open', '--', '/bin/sh', '-c', 'printf hello; exit 127')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 127)
        self.assertEqual(self.cli('capture', pane), 'hello')
        self.cli('send', pane, data=b'x', failure='Exited')

    def test_one_terminal_responder_no_echo_and_detached_output(self):
        # The child sees the actual raw reply, not a keeper-side acknowledgement.
        code = """import os, tty, select
tty.setraw(0)
os.write(1,b'\\x1b[6n')
assert select.select([0],[],[],2)[0]
reply=os.read(0,64)
assert reply==b'\\x1b[1;1R', reply
assert not select.select([0],[],[],0.05)[0]
os.write(1,b'probe-ready')
message=os.read(0,32)
assert message==b'silent'
os.write(1,b'\\r\\nqueried-once')
"""
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', code)
        fd, reader = self.attach(pane, '--read-only')
        until(fd, b'probe-ready')
        os.write(fd, b'\x1d')
        self.assertEqual(reader.wait(timeout=4), 0)
        self.cli('send', pane, data=b'silent')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        result = self.cli('capture', pane)
        self.assertIn('queried-once', result)
        self.assertNotIn('silent', result)


if __name__ == '__main__':
    unittest.main(verbosity=2)
