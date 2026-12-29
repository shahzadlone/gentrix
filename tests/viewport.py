"""Independent wire consumer against live Linux PTYs."""
import json
import os
import socket
import struct
import unittest

from runtime import LocalDesk, until


class Viewport(LocalDesk):
    def connect_view(self, target, mapped=False):
        stream = socket.socket(socket.AF_UNIX)
        self.addCleanup(stream.close)
        stream.settimeout(5)
        stream.connect(str(self.root / 'gentrix/gentrix-node.sock'))
        reader = stream.makefile('rb')
        self.addCleanup(reader.close)

        def send(record):
            data = json.dumps(record).encode()
            stream.sendall(struct.pack('>I', len(data)) + data)

        def receive():
            length, = struct.unpack('>I', reader.read(4))
            return json.loads(reader.read(length))

        methods = ['viewport.v1', 'pane.history']
        if mapped:
            methods.append('viewport.cells')
        send(dict(min=1, max=1, platform='linux', role='client', required=methods,
                  optional=[], limits=dict(control=65536, input=1024, outstanding=1)))
        self.assertEqual(receive()['welcome']['instance'], target['instance'])
        seq = 0

        def request(after=None, stall=False):
            nonlocal seq
            seq += 1
            if after == 'history':
                history = dict(target=target, frame=None, start=0, count=1)
                send(dict(callId=str(seq), action=dict(history=history)))
                return receive()['outcome']['history']['rows'][0]
            send(dict(callId=str(seq), action=dict(viewport=dict(target=target, after=after))))
            reply = receive()
            self.assertEqual(reply['callId'], str(seq))
            if 'refused' in reply['outcome']:
                return reply['outcome']['refused']
            cut = reply['outcome']['viewport']
            self.assertEqual(cut['target'], target)
            self.assertEqual(cut.get('mapped', False), mapped)
            if stall:
                return cut
            rows = {}
            for n in cut['lengths']:
                self.assertLessEqual(n, 256 << 10)
                data = reader.read(n)
                y, wrap, length, count = struct.unpack_from('>HBIH', data)
                self.assertNotIn(y, rows)
                text = data[9:9+length].decode()
                end = 9 + length + count * 18
                styles = list(struct.iter_unpack('>IIIIH', data[9+length:end]))
                self.assertEqual(len(styles), count)
                rows[y] = (text, wrap, styles)
                if mapped:
                    rows[y] += (list(struct.iter_unpack('>HBI', data[end:])),)
                else:
                    self.assertEqual(end, n)
            return cut, rows
        return request

    def test_cell_map_is_optional_and_shared_with_history(self):
        text = 'ab界e\u0301\U0001f600!'
        pane = self.cli('open', '--', '/usr/bin/python3', '-c',
                        f'import os; os.write(1, ({text!r} + "\\n"*24 + {text!r}).encode())')
        final = json.loads(self.cli('wait', pane, '3'))
        mapped = self.connect_view(final['target'], True)
        legacy = self.connect_view(final['target'])
        cut, rows = mapped()
        spans = [(2, 2, 1), (4, 1, 2), (5, 2, 2)]
        self.assertEqual(rows[23], (text, 0, [], spans))
        self.assertEqual(rows[1], ('', 0, [], []))
        base, plain = legacy()
        self.assertEqual(base['frame'], cut['frame'])
        self.assertNotIn('mapped', base)
        self.assertEqual(plain[23], (text, 0, []))
        self.assertEqual(legacy('history'), dict(text=text, wrapped=False))
        self.assertEqual(mapped('history'), dict(text=text, wrapped=False, spans=[list(s) for s in spans]))
        self.assertEqual(mapped(), (cut, rows))

    def test_damage_is_relative_to_each_observer_and_resize_rebases(self):
        os.mkfifo(self.root / 'ready')
        fd = os.open(self.root / 'ready', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, fd)
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, tty
tty.setraw(0)
out = os.open('ready', os.O_WRONLY)
for data in [b'\x1b[?1h\x1b[?2004h\x1b[6 q\x1b[38;2;10;20;30m' + '界\U0001f600'.encode(),
             b'\x1b[0m\x1b[2;1Hsecond', b'\x1b[5;1Hfifth', b'\x1b[?1049hother',
             b'\x1b[H' + b'\x1b[31ma\x1b[32mb' * 24000]:
    os.write(1, data + b'\x1b[6n')
    while os.read(0, 1) != b'R': pass
    os.write(out, b'parsed')
    os.read(0, 1)
''')
        until(fd, b'parsed')
        target = self.status(pane)['target']
        fast = self.connect_view(target)
        slow = self.connect_view(target)
        first, rows = slow()
        self.assertEqual(len(rows), 24)
        self.assertEqual(rows[0], ('界\U0001f600', 0, [(0, 3, 0x0a141e, 0xffffffff, 0)]))
        self.assertEqual(first['cursor'], dict(column=4, row=0, utf16=3))
        self.assertEqual(first['modes'], dict(applicationCursor=True, bracketedPaste=True,
                                             alternate=False, cursorShape=1))
        self.assertEqual(fast(), (first, rows))

        def advance():
            self.cli('send', pane, data=b'x')
            until(fd, b'parsed')

        advance()
        second, rows = fast(first['frame'])
        self.assertEqual(second['base'], first['frame'])
        self.assertEqual(rows, {1: ('second', 0, [])})
        advance()
        third, rows = fast(second['frame'])
        self.assertEqual(rows, {4: ('fifth', 0, [])})
        catchup, rows = slow(first['frame'])
        self.assertEqual(catchup['frame'], third['frame'])
        self.assertEqual(set(rows), {1, 4})
        self.assertGreater(int(third['parsed']), int(second['parsed']))
        self.assertEqual(fast('18446744073709551615'), 'gap')
        advance()
        alternate, rows = fast(third['frame'])
        self.assertIsNone(alternate['base'])
        self.assertTrue(alternate['modes']['alternate'])
        self.assertEqual(len(rows), 24)
        self.cli('resize', pane, '240', '200')
        resized, rows = fast(alternate['frame'])
        self.assertIsNone(resized['base'])
        self.assertGreater(int(resized['geometry']), int(alternate['geometry']))
        self.assertEqual(len(rows), 200)
        advance()
        blocked = slow(stall=True)
        self.assertGreater(sum(blocked['lengths']), 256 << 10)
        full, rows = fast(resized['frame'])
        self.assertEqual(full['frame'], blocked['frame'])
        self.assertEqual(len(rows[199][2]), 240)
        self.assertEqual(rows[199][0], 'ab' * 120)
        self.cli('send', pane, data=b'q')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
