"""Linux architecture probes. Only disposable PTYs, socket pairs and a local SQLite file."""
from contextlib import closing
import fcntl
import os
from pathlib import Path
import pty
import select
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import termios
import time
import tty
import unittest


BURST = 512 * 1024


def writer():
    # The child is a new session leader. Make the PTY its controlling terminal.
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    tty.setraw(0)
    print(os.getpid(), flush=True)
    if os.read(0, 1) != b'!':
        raise RuntimeError('expected start')
    sys.stdout.buffer.write(b'x' * BURST)
    sys.stdout.buffer.flush()
    if os.read(0, 1) != b'?':
        raise RuntimeError('expected resize query')
    print(os.getpid(), *termios.tcgetwinsize(0), flush=True)


def stalled_viewer():
    print(int(sys.stdin.buffer.readline()), flush=True)
    signal.pause()  # Connected but never drains output.


def start(role, **kwargs):
    return subprocess.Popen([sys.executable, '-I', __file__, role], **kwargs)


def reap(child):
    if child.poll() is None:
        child.kill()
    child.wait(timeout=3)


class Boundaries(unittest.TestCase):
    def test_writer_release_bytes_submit_partial_line(self):
        # Exercise the byte sequence from portable-pty's UnixMasterWriter::drop,
        # not the Rust crate. The only consumer is a canonical line reader.
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        attrs = termios.tcgetattr(slave)
        attrs[3] = (attrs[3] | termios.ICANON) & ~termios.ECHO
        termios.tcsetattr(slave, termios.TCSANOW, attrs)
        eof = attrs[6][termios.VEOF]
        self.assertNotEqual(eof, b'\0')
        os.write(master, b'unsent')
        os.close(os.dup(master))
        self.assertFalse(select.select([slave], [], [], 0)[0])
        os.write(master, b'\n' + eof)
        for expected in (b'unsent\n', b''):
            self.assertTrue(select.select([slave], [], [], 2)[0])
            self.assertEqual(os.read(slave, 64), expected)
        print('Canonical PTY: duplicate close did not submit; newline + VEOF delivered pending line then EOF')

    def test_viewer_loss_during_output(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        with os.fdopen(slave, 'rb') as terminal:
            child = start('writer', stdin=terminal, stdout=terminal, start_new_session=True)
        self.addCleanup(reap, child)
        deadline = time.monotonic() + 5

        def read(fd, limit):
            if not select.select([fd], [], [], max(0, deadline - time.monotonic()))[0]:
                self.fail('stalled PTY or viewer')
            data = os.read(fd, limit)
            self.assertTrue(data, 'unexpected end of stream')
            return data

        def line(fd):
            result = bytearray()
            while not result.endswith(b'\n'):
                result.extend(read(fd, 128))
            return result

        identity = line(master)
        self.assertEqual(int(identity), child.pid)
        self.assertEqual(os.tcgetpgrp(master), child.pid)
        tx, rx = socket.socketpair()
        with tx, rx:
            tx.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 8192)
            viewer = start('viewer', stdin=rx, stdout=subprocess.PIPE)
            self.addCleanup(viewer.stdout.close)
            self.addCleanup(reap, viewer)
            rx.close()
            tx.sendall(identity)
            self.assertEqual(line(viewer.stdout.fileno()), identity)
            tx.setblocking(False)
            os.write(master, b'!')
            drained = sent = 0
            while drained < BURST:
                chunk = read(master, min(16384, BURST - drained))
                self.assertEqual(chunk, b'x' * len(chunk))
                drained += len(chunk)
                if viewer.returncode is not None:
                    continue
                try:
                    sent += tx.send(chunk)
                except BlockingIOError:
                    # Abandon this stream, not the PTY. No unbounded retry queue.
                    viewer.kill()
                    self.assertEqual(viewer.wait(timeout=3), -signal.SIGKILL)
            self.assertIsNotNone(viewer.returncode, 'viewer never reached pressure')
            self.assertLess(sent, drained)

        # A new observer receives fresh evidence, not the missing suffix presented as continuous.
        termios.tcsetwinsize(master, (37, 113))
        os.write(master, b'?')
        report = line(master)
        tx, rx = socket.socketpair()
        with tx, rx:
            tx.sendall(report)
            tx.shutdown(socket.SHUT_WR)
            observed = subprocess.check_output(['/bin/cat'], stdin=rx, timeout=3)
        self.assertEqual(observed, f'{child.pid} 37 113\n'.encode())
        self.assertEqual(child.wait(timeout=3), 0)
        print(f'PTY: {drained} bytes drained, {sent} accepted by stalled socket; same child after viewer loss, 37x113')

    def test_catalog_stale_reader(self):
        # Compare two connections on one disk. No attempt at a replicated transaction.
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'candidate.db'
            with closing(sqlite3.connect(path, isolation_level=None, timeout=0)) as old, \
                    closing(sqlite3.connect(path, isolation_level=None, timeout=0)) as owner:
                self.assertEqual(owner.execute('PRAGMA journal_mode=WAL').fetchone(), ('wal',))
                owner.execute('PRAGMA synchronous=FULL')
                owner.execute('CREATE TABLE request(id PRIMARY KEY, rev INTEGER, decision TEXT)')
                owner.execute('INSERT INTO request VALUES (1, 4, NULL)')
                old.execute('BEGIN')
                self.assertEqual(old.execute('SELECT rev FROM request').fetchone(), (4,))
                decide = 'UPDATE request SET rev=rev+1, decision=? WHERE id=1 AND rev=4 AND decision IS NULL'
                self.assertEqual(owner.execute(decide, ('decline',)).rowcount, 1)
                self.assertEqual(old.execute('SELECT rev FROM request').fetchone(), (4,))
                with self.assertRaises(sqlite3.OperationalError) as conflict:
                    old.execute(decide, ('allow',))
                self.assertEqual(conflict.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY_SNAPSHOT)
                old.execute('ROLLBACK')
                self.assertEqual(old.execute(decide, ('allow',)).rowcount, 0)
            with closing(sqlite3.connect(path)) as reopened:
                self.assertEqual(reopened.execute('SELECT * FROM request').fetchall(), [(1, 5, 'decline')])
        print(f'SQLite {sqlite3.sqlite_version}: stale snapshot rejected; old revision updated zero rows after rollback')


if __name__ == '__main__':
    if sys.argv[1:] == ['writer']:
        writer()
    elif sys.argv[1:] == ['viewer']:
        stalled_viewer()
    else:
        unittest.main(verbosity=2)
