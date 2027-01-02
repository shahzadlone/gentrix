"""Public paste requests, independently observed on the actual slave."""
import json
import os
import select
import socket
import subprocess as sp
import unittest

from runtime import LocalDesk, until


class Paste(LocalDesk):
    def probe(self, code):
        os.mkfifo(self.root / 'ready')
        fd = os.open(self.root / 'ready', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, fd)
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
os.write(1, b'\x1b[?2004h\x1b[6n')
while os.read(0, 1) != b'R': pass
with open('ready', 'w') as f: print('ready', file=f)
''' + code)
        until(fd, b'ready')
        return pane

    def test_one_named_key_uses_the_live_mode_and_only_the_requested_occupant(self):
        pane = self.probe(r'''
def through_marker():
    while True:
        data = os.read(0, 4096)
        log.write(data)
        if data.endswith(b'!'): return
with open('gestures', 'wb') as log:
    through_marker()
    os.write(1, b'\x1b[?1hcursor-keys')
    through_marker()
    os.write(1, b'\x1b[>11uall-keys')
    through_marker()
''')
        address = json.loads(self.cli('address', pane))
        task = 'task:' + address['task']
        pin = ('--target', json.dumps(address['target']))
        other = self.cli('split', task, 'right', '1', '--', '/bin/cat')
        expected = bytearray()
        def stroke(key, encoded):
            self.assertEqual(self.cli('key', task, key, *pin, data=b'not input'), str(len(encoded)), key)
            expected.extend(encoded)

        def advance():
            self.assertEqual(self.cli('send', task, *pin, data=b'!'), '1')
            expected.extend(b'!')

        stroke('Up', b'\x1b[A')
        stroke('Ctrl+C', b'\x03')
        stroke('Alt+x', b'\x1bx')
        stroke('Shift+2', b'@')
        stroke('Ctrl+]', b'\x1d')
        stroke('Space', b' ')
        stroke('Tab', b'\t')
        stroke('Shift+Tab', b'\x1b[Z')
        stroke('Backspace', b'\x7f')
        stroke('Escape', b'\x1b')
        stroke('Enter', b'\r')
        stroke('F1', b'\x1bOP')
        advance()
        self.cli('wait-output', pane, '3', '--screen', 'cursor-keys')
        cursor = json.loads(self.cli('controls', task, *pin))
        self.assertEqual(cursor['modes'], dict(applicationCursor=True, bracketedPaste=True, alternate=False, kittyFlags=0))
        stroke('up', b'\x1bOA')
        stroke('Ctrl+Up', b'\x1b[1;5A')
        self.assertEqual(self.cli('paste', task, '--bracketed', *pin, data=b'Enter'), '5')
        expected.extend(b'\x1b[200~Enter\x1b[201~')
        advance()
        self.cli('wait-output', pane, '3', '--screen', 'all-keys')
        kitty = json.loads(self.cli('controls', task, *pin))
        self.assertEqual(kitty['modes'], dict(cursor['modes'], kittyFlags=11))
        stroke('CTRL+k', b'\x1b[107;5u\x1b[107;5:3u')
        stroke('Shift+Enter', b'\x1b[13;2u\x1b[13;2:3u')
        stroke('Shift+1', b'\x1b[49;2u\x1b[49;2:3u')
        stroke('KP5', b'\x1b[57404u\x1b[57404;1:3u')
        stroke('F25', b'\x1b[57388u\x1b[57388;1:3u')
        advance()
        self.assertEqual(json.loads(self.cli('wait', task, '3'))['exit'], 0)
        self.assertEqual((self.root / 'gestures').read_bytes(), expected)
        self.assertEqual(self.status(other)['grants']['writer']['generation'], '0')
        self.assertEqual(self.cli('capture', other), '')

    def test_key_and_literal_control_refusals_precede_a_grant(self):
        pane = self.cli('open', '--', '/bin/cat')
        address = json.loads(self.cli('address', pane))
        task = 'task:' + address['task']
        target = address['target']
        before = self.status(pane)
        pin = ('--target', json.dumps(target))
        for args in [(), ('Ctrl',), ('Ctrl+',), ('Ctrl+Ctrl+C',), ('Meta+C',), ('x',),
                     ('Shift++',), ('Ctrl+@',), ('Escape Enter',), ('Enter', 'Enter'), ('Esc\n',),
                     ('A' * 4096,), ('é',), ('F0',), ('F01',), ('F26',), ('KP10',), ('Left', *pin)]:
            self.cli('key', task, *args, *pin, failure='expected one key')
        self.cli('key', 'label:wrong', 'Enter', failure='address first')
        for changed in [dict(target, occupant='2'), dict(target, run='2' * 32),
                        dict(target, instance=dict(target['instance'], keeper='2' * 32))]:
            stale = ('--target', json.dumps(changed))
            self.cli('key', task, 'Enter', *stale, failure='Stale')
            self.cli('paste', task, *stale, data=b'bad\n', failure='Stale')
            self.cli('send', task, *stale, failure='Stale')
            self.cli('resize', pane, '103', '27', *stale, failure='Stale')
        self.assertEqual(self.status(pane), before)
        resized = json.loads(self.cli('resize', task, '103', '27', *pin))
        self.assertEqual(resized['size'], dict(cols=103, rows=27))
        self.assertEqual(resized['grants']['writer'], before['grants']['writer'])
        self.cli('paste', task, *pin, data=b'draft')
        observer, _ = self.attach(pane, '--read-only')
        until(observer, b'draft')
        self.assertEqual(self.cli('key', pane, 'Enter'), '1')
        until(observer, b'draft')  # incremental repaint of the second row
        self.assertEqual(self.cli('capture', task), 'draft\ndraft')
        writer, process = self.attach(pane)
        until(writer, b'draft')
        held = self.status(pane)['grants']
        self.cli('key', task, 'Ctrl+C', *pin, failure='Busy')
        self.assertEqual(self.status(pane)['grants'], held)
        os.write(writer, b'\x1d')
        self.assertEqual(process.wait(timeout=4), 0)
        self.cli('park', address['tab'], '1', 'unlimited')
        parked = self.status(pane)['grants']
        self.cli('key', task, 'Enter', *pin, failure='Busy')
        self.assertEqual(self.status(pane)['grants'], parked)
        self.assertEqual(self.cli('capture', task), 'draft\ndraft')

    def test_stalled_stdin_neither_holds_a_writer_nor_follows_the_next_turn(self):
        pane = self.cli('open', '--', '/bin/sh', '-c', 'read -r line; echo "confirmed $line"')
        pin = ('--target', json.dumps(self.status(pane)['target']))
        for index, verb in enumerate(('send', 'paste')):
            # Wait for the CLI to consume a full pipe, leaving EOF pending.
            # This observes the read instead of racing client startup.
            with sp.Popen([self.bin / 'gentrix', verb, pane, *pin], cwd=self.root, env=self.env,
                          stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE, pipesize=4096) as pending:
                self.assertEqual(os.write(pending.stdin.fileno(), b'x' * 4096), 4096)
                self.assertTrue(select.select([], [pending.stdin], [], 3)[1])
                self.assertIsNone(pending.poll())
                before = self.status(pane)['grants']['writer']
                self.assertEqual(before, dict(owner=None, generation=str(index)))
                self.cli('send', pane, data=b'draft')
                after = self.status(pane)['grants']['writer']
                self.assertEqual(after, dict(owner=None, generation=str(index + 1)))
                out, err = pending.communicate(timeout=3)
                self.assertNotEqual(pending.returncode, 0)
                self.assertEqual(out, b'')
                self.assertIn(b'Stale', err)
                self.assertEqual(self.status(pane)['grants']['writer'], after)
        self.cli('key', pane, 'Enter')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        self.assertEqual(self.cli('capture', pane, *pin), 'draftdraft\nconfirmed draftdraft')

    def test_generation_checks_the_requested_right_and_requires_a_target(self):
        pane = self.cli('open', '--', '/bin/sh', '-c', 'read -r line; echo "confirmed $line"')
        sample = json.loads(self.cli('controls', pane))
        pin = ('--target', json.dumps(sample['target']))
        original = ('--generation', sample['grants']['writer']['generation'], *pin)
        self.cli('send', pane, '--generation', '0', data=b'wrong', failure='requires --target')
        for generation in ['01', '+0', '-1', '', str(2**64)]:
            self.cli('key', pane, 'Enter', '--generation', generation, *pin, failure='Gentrix ·')
        self.cli('send', pane, *original, data=b'first')
        self.cli('resize', pane, '88', '28', *original)
        changed = json.loads(self.cli('controls', pane))
        self.assertEqual(changed['size'], dict(cols=88, rows=28))
        for verb, args in [('key', ['Enter']), ('send', []), ('paste', []), ('resize', ['80', '24'])]:
            self.cli(verb, pane, *args, *original, data=b'wrong', failure='Stale')
        self.assertEqual(json.loads(self.cli('controls', pane)), changed)
        self.cli('paste', pane, '--generation', '1', *pin, data=b'-second')
        self.cli('key', pane, 'Enter', '--generation', '2', *pin)
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        self.assertEqual(self.cli('capture', pane, *pin), 'first-second\nconfirmed first-second')
        self.assertEqual(self.status(pane)['grants']['size'], changed['grants']['size'])

    def test_explicit_submit_requires_an_exact_free_turn_and_never_replays(self):
        # Keep plain paste enabled regardless of the system readline defaults.
        pane = self.cli('open', '--', '/bin/bash', '--noprofile', '--norc', '--noediting', '-i')
        self.cli('wait-output', pane, '3', '--screen', 'gx-ready>')
        before = self.status(pane)
        pin = ('--target', json.dumps(before['target']))
        guard = ('--generation', '0', *pin)
        submit = ('paste', pane, '--submit')
        self.cli(*submit, *pin, data=b'wrong', failure='requires --generation')
        self.cli(*submit, '--generation', '0', data=b'wrong', failure='requires --target')
        for invalid in (b'', b'\r\n', b'  \n', b'\t', b'\xff', b'bad\r', b'read\nagain\n', b'a' * 16385 + b'\r\n'):
            self.cli(*submit, *guard, data=invalid, failure='nonblank' if not invalid.strip() else 'invalid paste')
        self.assertEqual(self.status(pane), before)
        command = b'echo exactly-once >> proof'
        self.assertEqual(self.cli(*submit, *guard, data=command + b'\r\n'), str(len(command)))
        self.cli(*submit, *guard, data=command, failure='Stale')
        self.assertEqual(self.cli(*submit, '--generation', '1', *pin, data=b'exit 14\n'), '7')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 14)
        self.assertEqual((self.root / 'proof').read_bytes(), b'exactly-once\n')
        self.assertEqual(self.status(pane)['grants']['writer']['generation'], '2')

    def test_bracketed_submit_finishes_before_one_live_encoded_enter(self):
        pane = self.probe(r'''
with open('gestures', 'wb') as log:
    def through(marker):
        data = bytearray()
        while not data.endswith(marker):
            data.extend(os.read(0, 4096))
        log.write(data)
    through(b'\r')
    os.write(1, b'\x1b[>11ukitty-ready')
    through(b'!')
''')
        pin = ('--target', json.dumps(self.status(pane)['target']))
        self.cli('paste', pane, '--submit', '--generation', '0', *pin, data=b'wrong', failure='Stale')
        submit = ('paste', pane, '--bracketed', '--submit', '--generation')
        self.assertEqual(self.cli(*submit, '1', *pin, data=b'one\n\n'), '4')
        self.cli('wait-output', pane, '3', '--screen', 'kitty-ready')
        expected = bytearray(b'\x1b[200~one\n\x1b[201~\r')
        for i, n in enumerate((1, 16384, 16385, 65536), start=2):
            body = b'a' * n if n <= 16384 else b'x' * 16383 + 'é'.encode() + b'\t' * (n - 16385)
            self.assertEqual(self.cli(*submit, str(i), *pin, data=body + b'\r\n'), str(n))
            expected.extend(b'\x1b[200~' + body + b'\x1b[201~\x1b[13u\x1b[13;1:3u')
        for bad in (b'\x1b[201~', b'\t\n', b'a' * 65537 + b'\n', b'a' * 65536 + b'\r\nextra'):
            self.cli(*submit, '6', *pin, data=bad, failure='invalid paste' if bad.strip() else 'nonblank')
        self.cli('send', pane, data=b'!')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        self.assertEqual((self.root / 'gestures').read_bytes(), expected + b'!')

    def test_stopped_submit_can_only_finish_the_delimiter(self):
        os.mkfifo(self.root / 'drain')
        pane = self.probe(r'''
start = os.read(0, 6)
os.write(1, b'prefix-read')
with open('drain') as f: f.readline()
with open('bytes', 'wb') as f:
    data = bytearray(start)
    while b'\x1b[201~' not in data:
        data.extend(os.read(0, 4096))
    f.write(data)
    os.write(1, b'framing-drained')
    while True:
        data = os.read(0, 4096)
        f.write(data)
        if data.endswith(b'!'): break
''')
        pin = ('--target', json.dumps(self.status(pane)['target']))
        with sp.Popen([self.bin / 'gentrix', 'paste', pane, '--bracketed', '--submit', '--generation', '0', *pin],
                      cwd=self.root, env=self.env, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE) as process:
            process.stdin.write(b'a' * 65536)
            process.stdin.close()
            self.cli('wait-output', pane, '3', '--screen', 'prefix-read')
            controls = json.loads(self.cli('controls', pane))
            self.assertTrue(controls['paste']['pending'])
            self.assertIsNotNone(controls['grants']['writer']['owner'])
            self.cli('key', pane, 'Enter', *pin, failure='Busy')
            self.assertNotEqual(process.wait(timeout=5), 0)
            self.assertIn(b'paste stopped after', process.stderr.read())
            self.assertEqual(process.stdout.read(), b'')
        with (self.root / 'drain').open('w') as f:
            print('continue', file=f)
        self.cli('wait-output', pane, '3', '--screen', 'framing-drained')
        receipt = json.loads(self.cli('controls', pane))['paste']['interrupted']
        self.assertFalse(receipt['uncertain'])
        self.assertLess(receipt['written'], 65536)
        self.cli('ack-paste', pane, receipt['generation'], *pin)
        self.cli('send', pane, data=b'!')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        self.assertEqual((self.root / 'bytes').read_bytes(), b'\x1b[200~' + b'a' * receipt['written'] + b'\x1b[201~!')

    def test_bounds_and_bracketed_paste_are_exact(self):
        sizes = (1, 16383, 16384, 16385, 65535, 65536)
        pane = self.probe('''
with open('bytes', 'wb') as f:
    remaining = %d
    while remaining:
        data = os.read(0, min(remaining, 4096))
        f.write(data)
        remaining -= len(data)
''' % (sum(sizes) + len(sizes) * 12))
        self.cli('paste', pane, data=b'not bracketed', failure='Stale')
        for bad in (b'', b'\x1b[201~', b'text\r', b'\xff', b'x' * 65537):
            self.cli('paste', pane, '--bracketed', data=bad, failure='invalid paste')
        expected = bytearray()
        for n in sizes:
            data = b'x' * n
            if n > 16384:
                data = b'x' * 16383 + 'é'.encode() + b'\n' * (n - 16385)
            expected.extend(b'\x1b[200~' + data + b'\x1b[201~')
            self.assertEqual(self.cli('paste', pane, '--bracketed', data=data), str(n))
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        self.assertEqual((self.root / 'bytes').read_bytes(), expected)

    def test_plain_does_not_inject_commands(self):
        pane = self.cli('open', '--', '/bin/cat')
        self.cli('paste', pane, '--bracketed', data=b'not supported', failure='Stale')
        for bad in (b'command\n', b'\t', b'\0', b'a' * 16385):
            self.cli('paste', pane, data=bad, failure='invalid paste')
        self.assertEqual(self.cli('paste', pane, data=b'plain'), '5')
        self.cli('send', pane, data=b'\n')
        fd, _ = self.attach(pane, '--read-only')
        until(fd, b'plain\r\nplain')
        self.assertEqual(self.cli('capture', pane), 'plain\nplain')

    def test_stalled_slave_discards_tail_and_closes_delimiter(self):
        os.mkfifo(self.root / 'go')
        pane = self.probe(r'''
with open('go') as f: f.readline()
data = bytearray()
while not data.endswith(b'\x1b[201~'):
    data.extend(os.read(0, 4096))
with open('received', 'wb') as f: f.write(data)
os.write(1, b'drained')
assert os.read(0, 32) == b'fresh'
''')
        self.cli('paste', pane, '--bracketed', data=b'z' * 65536, failure='paste stopped after')
        receipt = json.loads(self.cli('paste-status', pane))['paste_state']['interrupted']
        controls = json.loads(self.cli('controls', pane))
        self.assertEqual(controls['paste']['interrupted'], receipt)
        self.assertEqual(controls['grants']['writer']['generation'], receipt['generation'])
        self.assertNotIn('zzzz', json.dumps(controls))
        self.assertEqual(receipt['total'], 65536)
        self.assertFalse(receipt['uncertain'])
        self.cli('ack-paste', pane, '0', failure='Stale')
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.cli('park', tab['id'], tab['revision'], failure='Conflict')
        watcher, _ = self.attach(pane, '--read-only')
        self.cli('send', pane, data=b'wrong', failure='Busy')
        self.cli('key', pane, 'Enter', failure='Busy')
        with (self.root / 'go').open('w') as f:
            print('read', file=f)
        until(watcher, b'drained')
        self.cli('send', pane, data=b'wrong', failure='Busy')
        self.cli('key', pane, 'Ctrl+C', failure='Busy')
        target = controls['target']
        address = 'task:' + json.loads(self.cli('address', pane))['task']
        stale = json.dumps(dict(target, run='4' * 32))
        self.cli('paste-status', address, '--target', stale, failure='Stale')
        self.cli('ack-paste', address, receipt['generation'], '--target', stale, failure='Stale')
        pinned = ('--target', json.dumps(target))
        self.assertEqual(json.loads(self.cli('paste-status', address, *pinned))['paste_state'],
                         dict(pending=False, interrupted=receipt))
        self.assertEqual(json.loads(self.cli('ack-paste', address, receipt['generation'], *pinned)), {'accepted': {}})
        self.assertEqual(json.loads(self.cli('controls', pane))['paste'], dict(pending=False, interrupted=None))
        self.cli('ack-paste', pane, receipt['generation'], failure='Stale')
        self.cli('send', pane, data=b'fresh')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        data = (self.root / 'received').read_bytes()
        self.assertGreater(len(data), 12)
        self.assertEqual(len(data)-12, receipt['written'])
        self.assertLess(len(data), 65536 + 12)
        self.assertEqual(data, b'\x1b[200~' + b'z' * (len(data) - 12) + b'\x1b[201~')

    def test_uncommitted_paste_has_no_pty_effect_and_blocks_handoff(self):
        pane = self.probe('''
with open('received', 'wb') as f: f.write(os.read(0, 4096))
''')
        target = self.status(pane)['target']
        with socket.socket(socket.AF_UNIX) as stream:
            stream.settimeout(5)
            stream.connect(str(self.root / 'gentrix/gentrix-node.sock'))
            with stream.makefile('rb') as reader:
                def rpc(record, data=b''):
                    body = json.dumps(record).encode()
                    stream.sendall(len(body).to_bytes(4, 'big') + body + data)
                    return json.loads(reader.read(int.from_bytes(reader.read(4), 'big')))
                hello = rpc(dict(min=1, max=1, platform='linux', role='client',
                                 required=['terminal.paste', 'terminal.input', 'terminal.key', 'view.attach'],
                                 optional=[], limits=dict(control=65536, input=1024, outstanding=1)))
                self.assertIn('welcome', hello)
                view = rpc(dict(callId='1', action=dict(attach=dict(target=target))))['outcome']['attached']['view']
                grant = rpc(dict(callId='2', action=dict(grant=dict(view=view, right='write', expected='0'))))
                generation = grant['outcome']['granted']['generation']
                event = dict(view=view, target=target, kind='paste_start', generation=generation, sequence='1', length=4)
                self.assertEqual(rpc(dict(callId='3', action=dict(input=event)), b'held')['outcome'], {'staged': {'bytes': 4}})
                snapshot = json.loads(self.cli('controls', pane))
                self.assertEqual(snapshot['paste'], dict(pending=True, interrupted=None))
                self.assertEqual(snapshot['grants']['writer'], dict(owner=view, generation=generation))
                key = dict(event, kind='key', sequence='2')
                self.assertEqual(rpc(dict(callId='4', action=dict(input=key)), b'\x01\x04\0c')['outcome'],
                                 {'refused': 'conflict'})
                self.cli('send', pane, data=b'wrong', failure='Busy')
                release = dict(view=view, right='write', expected=generation)
                self.assertEqual(rpc(dict(callId='5', action=dict(release=release)))['outcome'], {'refused': 'busy'})
                self.assertEqual(rpc(dict(callId='6', action=dict(detach=dict(view=view))))['outcome'], {'accepted': {}})
        self.cli('send', pane, data=b'fresh')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)
        self.assertEqual((self.root / 'received').read_bytes(), b'fresh')


if __name__ == '__main__':
    unittest.main(verbosity=2)
