"""Public paste requests, independently observed on the actual slave."""
import json
import os
import socket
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
        with (self.root / 'go').open('w') as f:
            print('read', file=f)
        until(watcher, b'drained')
        self.cli('send', pane, data=b'wrong', failure='Busy')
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
