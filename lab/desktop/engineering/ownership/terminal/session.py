"""Operate a split keeper through its regular admission node and two grants."""
from contextlib import contextmanager, ExitStack
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
from time import monotonic

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3] / 'keeper'))
import trial

ENTER, LEAVE = b'\x1b[?1049h', b'\x1b[?1049l'
RESET = b'\x1b[2J\x1b[H'
FLAGS = ('clipping', 'displaced', 'truncated', 'copy_too_large')


def digest(data):
    return sha256(data).hexdigest()


def fragments(data):
    return [bytes([v]) for v in data]


class Pane:
    def __init__(self, rig):
        self.rig = rig
        self.attach()

    def attach(self):
        self.client = trial.Stream(self.rig)
        self.client.grant('writer')
        self.size = self.client.grant('size')

    def study(self, cmd):
        return self.client.ask('study ' + cmd)

    def warnings(self):
        tag, bits = self.study('warnings').split()
        assert tag == 'warnings'
        return [name for i, name in enumerate(FLAGS) if int(bits) & (1 << i)]

    def pss(self):
        return trial.memory([self.rig.owner.pid])['pss_kib']

    def output(self, start):
        tag, first, last, *data = self.client.ask(f'tail {start}').split()
        assert tag in ('tail', 'gap')
        buf = bytes.fromhex(data[0]) if data else b''
        assert len(buf) == int(last) - int(first)
        return int(first), buf

    def emit(self, chunks):
        # Each byte-sized piece must cross a separate keeper read and VT write.
        # Acknowledgement is the actual PTY byte offset, not a timer or file flag.
        frame = self.client.get()
        start = expected = frame.offset
        for chunk in chunks:
            self.client.key(b'.')
            expected += len(chunk)
            frame = self.client.expect('', lambda s: s.offset >= expected)
            assert frame.offset == expected, (frame.offset, expected, frame.text[-160:])
        first, buf = self.output(start)
        stream = b''.join(chunks)
        assert buf == stream[first-start:] and len(buf) == min(len(stream), 65536)
        return frame

    def replace_node(self):
        # Wait for the keeper to revoke the old generation, not just for the
        # issuing process to exit. No resize or writer token is carried over.
        self.rig.node.kill()
        self.rig.node.wait(timeout=3)
        trial.until(lambda: self.study('warnings') == 'revoked', 'old controller revoked')
        self.rig.replace()

    def resize(self, cols, rows):
        start = trial.NOW()
        assert self.client.ask(f'resize {self.size} {cols} {rows}') == 'resized'
        elapsed = trial.elapsed(start)
        f = self.client.get()
        assert (f.cols, f.rows) == (cols, rows)
        return dict(size=[cols, rows], ms=elapsed, warnings=self.warnings(), pss_kib=self.pss())

    def capture(self, cmd='freeze'):
        tag, *values = self.study(cmd).split()
        if tag == 'overflow':
            need, limit, ns = map(int, values)
            return dict(ticket=None, bytes=need, limit=limit, ns=ns)
        assert tag == 'copy', (cmd, tag)
        ticket, size, offset, ns = map(int, values)
        return dict(ticket=ticket, bytes=size, offset=offset, ns=ns)

    def fetch(self, meta):
        size, ticket = meta['bytes'], meta['ticket']
        chunks = []
        for i in range(0, size, 16384):
            tag, issued, offset, data = self.study(f'read {ticket} {i}').split()
            assert (tag, int(issued), int(offset)) == ('page', ticket, i)
            chunk = bytes.fromhex(data)
            assert len(chunk) == min(size - i, 16384)
            chunks.append(chunk)
        text = b''.join(chunks)
        text.decode('utf8')  # Only decode once all pages are joined.
        return text

    def inspect(self, cmd='inspect'):
        return self.fetch(self.capture(cmd))

    def grid(self):
        tag, epoch, revision, _, text, meta = self.client.ask('grid-v1 0').split()
        assert tag == 'grid-v1' and epoch == self.rig.epoch
        assert self.client.get().revision == int(revision)
        return bytes.fromhex(text).decode().split('\n'), json.loads(meta)

    def vim(self, sizes):
        home = self.rig.home
        lines = ''.join(f'LINE-{i:03}\n' for i in range(1, 240))
        (home / 'notes').write_text(lines)
        start = self.client.get().offset
        self.client.key(b'V')
        frames = []
        for i, (w, h) in enumerate([(120, 40), *sizes]):
            if i:
                self.resize(w, h)
            status = f'SIZE-{w}x{h}-END'
            f = self.client.expect(status, lambda s: s.alt and not s.history)
            rows = f.text.splitlines()
            assert rows[0] == 'LINE-001' and status in rows[h-2]
            if i:
                assert rows[h-3] == f'LINE-{h-2:03}', rows
            if not i:
                # Ensure startup is complete before the first WINCH.
                self.client.key(b':call writefile(["ready"], "entered")\r')
                trial.until((home / 'entered').exists, 'Vim ready')
            frames.append(dict(size=[w, h], status=status, last=rows[h-3]))
        logged = (home / 'sizes').read_text().splitlines()
        assert logged == [f'{w}x{h}' for w, h in sizes]
        self.client.key(b'iDraft-\x1b:wq\r')
        deadline = monotonic() + 6
        while monotonic() < deadline:
            first, buf = self.output(start)
            if buf.endswith(b'\x1b]2;EXITED\x07'):
                break
        else:
            raise TimeoutError(buf[-100:])
        assert first == start and buf.count(ENTER) == buf.count(LEAVE) == 1
        assert (home / 'notes').read_text() == 'Draft-' + lines
        assert not self.client.get().alt
        return dict(frames=frames, events=logged, output_bytes=len(buf), saved_line='Draft-LINE-001',
                    file_sha256=digest((home / 'notes').read_bytes()))


@contextmanager
def session(arm, chunks, policy='original'):
    trial.BIN = Path.cwd() / ('owner-' + arm)
    with ExitStack() as stack:
        rig = trial.Rig(stack, 'keeper')
        p = Pane(rig)
        (rig.home / 'feed.py').symlink_to(HERE / 'feed.py')
        with (rig.home / 'chunks').open('wb') as out:
            for data in (RESET, *chunks):
                out.write(struct.pack('!I', len(data)))
                out.write(data)
        p.client.expect('lab $')
        p.client.key(b'exec python3 -B feed.py\r')
        p.client.expect('READY')
        assert not p.emit([RESET]).text.strip()
        assert p.study('arm ' + policy) == 'armed'
        try:
            yield p
            final_text = p.inspect()
            p.client.key(b'q')
            final = p.client.expect('', lambda f: f.drained and f.status.startswith(('exit:', 'signal:')))
            assert final.status == 'exit:0' and p.inspect() == final_text, final
        finally:
            assert p.client.ask(f'stop-v1 {rig.epoch}') == 'stopped'
            assert rig.owner.wait(timeout=4) == rig.node.wait(timeout=4) == 0
