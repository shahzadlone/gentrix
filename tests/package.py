"""Exercise private local packages. Run in its own process: network restrictions are inherited."""
from concurrent.futures import ThreadPoolExecutor
import ctypes as c
import errno
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import socket
import struct
import subprocess as sp
import tarfile
import tempfile
import time
import unittest

PACKAGES = Path(__file__).resolve().parents[1] / 'target/packages'


def offline():
    # Keep local Unix streams and PTYs, deny creating either IP socket family
    # for this process and its children. No namespace or elevated user needed.
    sec = c.CDLL('libseccomp.so.2')
    sec.seccomp_init.restype = c.c_void_p
    ctx = c.c_void_p(sec.seccomp_init(0x7fff0000))  # SCMP_ACT_ALLOW
    if not ctx.value:
        raise RuntimeError('cannot initialize offline test')
    class Comparison(c.Structure):
        _fields_ = [('argument', c.c_uint), ('op', c.c_int), ('a', c.c_uint64), ('b', c.c_uint64)]
    try:
        for family in (socket.AF_INET, socket.AF_INET6):
            rule = Comparison(0, 4, family, 0)  # SCMP_CMP_EQ
            if sec.seccomp_rule_add_array(ctx, 0x50000 | errno.EPERM,
                                         sec.seccomp_syscall_resolve_name(b'socket'), 1, c.byref(rule)):
                raise RuntimeError('cannot set offline rule')
        if sec.seccomp_load(ctx):
            raise RuntimeError('cannot enforce offline test')
    finally:
        sec.seccomp_release(ctx)


class IsolatedHome(unittest.TestCase):
    """No resident services. Stop only the original siblings launched in this home."""
    def prepare(self, cli):
        home = tempfile.TemporaryDirectory(prefix='gx-package-', dir='/tmp')
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.env = dict(HOME=home.name, PATH='/usr/bin:/bin', LANG='C.UTF-8', XDG_RUNTIME_DIR=home.name,
                        SHELL='/bin/sh', QT_QPA_PLATFORM='offscreen')
        self.cli = self.home / cli
        self.addCleanup(self.shutdown, 'gentrix-keeper')
        self.addCleanup(self.shutdown, 'gentrix-node')

    def shutdown(self, name):
        with socket.socket(socket.AF_UNIX) as s:
            try:
                s.connect(str(self.home / 'gentrix' / (name + '.sock')))
            except (FileNotFoundError, ConnectionRefusedError):
                return
            pid, uid, _ = struct.unpack('3i', s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            fd = os.pidfd_open(pid)
            try:
                self.assertEqual(uid, os.getuid())
                self.assertTrue(self.cli.with_name(name).samefile(f'/proc/{pid}/exe'))
                signal.pidfd_send_signal(fd, signal.SIGTERM)
                self.assertTrue(select.select([fd], [], [], 5)[0])
            finally:
                os.close(fd)

    def gx(self, *args):
        return sp.check_output([self.cli, *args], cwd=self.home, env=self.env, timeout=15,
                               stdin=sp.DEVNULL, text=True).strip()


class Package(IsolatedHome):
    def setUp(self):
        self.prepare('moved Gentrix/bin/gentrix')
        self.root = self.cli.parent.parent
        self.install('host')

    def install(self, component):
        with tarfile.open(PACKAGES / f'gentrix-{component}-linux-x86_64.tar') as tar:
            tar.extractall(self.root, filter='data')
        inventory = json.loads((self.root / f'{component}.json').read_text())
        for path, expected in inventory['sha256'].items():
            with (self.root / path).open('rb') as f:
                self.assertEqual(hashlib.file_digest(f, 'sha256').hexdigest(), expected)

    def test_desktop_launches_one_real_shell(self):
        self.launch_shell(self.home)

    def test_offline_explicit_folder_is_relative_to_the_caller(self):
        target = self.home / 'workspace' / 'physical' / 'leaf'
        target.mkdir(parents=True)
        (self.home / 'link').symlink_to(target)
        self.launch_shell(target.parent, '--cwd', 'link/..')

    def launch_shell(self, expected, *options):
        self.install('desktop')
        license = (self.root / 'licenses/commit-mono/LICENSE').read_text()
        self.assertIn('Eigil Nikolajsen', license)
        self.assertIn('SIL OPEN FONT LICENSE Version 1.1', license)
        with sp.Popen([self.root / 'bin/gentrix-qt', *options], cwd=self.home, env=self.env) as app:
            try:
                end = time.monotonic() + 12
                while not (self.home / 'gentrix/gentrix-node.sock').is_socket():
                    self.assertIsNone(app.poll())
                    self.assertLess(time.monotonic(), end)
                    time.sleep(0.02)
                while True:
                    rows = json.loads(self.gx('list'))
                    if rows and rows[0]['grants']['writer']['owner']:
                        break
                    self.assertLess(time.monotonic(), end)
                row, = rows
                self.assertTrue(Path(f"/proc/{row['pid']}/exe").samefile('/bin/sh'))
                self.assertTrue(Path(f"/proc/{row['pid']}/cwd").samefile(expected))
                while json.loads(self.gx('reminders'))['reminders']:
                    self.assertIsNone(app.poll())
                    self.assertLess(time.monotonic(), end)
            finally:
                app.terminate()
                app.wait(timeout=3)
        remaining, = json.loads(self.gx('list'))
        self.assertEqual(remaining['target'], row['target'])
        self.assertIsNone(remaining['exit'])

    def test_reconnect_requires_both_original_identities_and_never_creates_a_keeper(self):
        def refuse(boot, keeper, reason):
            result = sp.run([self.cli, 'reconnect', boot, keeper], cwd=self.home, env=self.env,
                            capture_output=True, text=True, timeout=15)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(reason, result.stderr)
            self.assertFalse(result.stdout)

        other = '1' * 32
        refuse(other, other, 'original keeper unavailable')
        self.assertFalse((self.home / 'gentrix/gentrix-keeper.sock').exists())
        pane = self.gx('open', '--', '/bin/cat')
        row, = json.loads(self.gx('list'))
        instance = row['target']['instance']
        boot, keeper = instance['boot'], instance['keeper']
        refuse(other, keeper, 'keeper changed')
        refuse(boot, other, 'keeper changed')
        self.shutdown('gentrix-node')
        refuse(boot, other, 'could not confirm the original keeper')
        with socket.socket(socket.AF_UNIX) as s:
            with self.assertRaises((ConnectionRefusedError, FileNotFoundError)):
                s.connect(str(self.home / 'gentrix/gentrix-node.sock'))
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _: json.loads(self.gx('reconnect', boot, keeper)), range(4)))
        for result in results:
            self.assertEqual(result['layout']['instance'], instance)
            tab, = result['layout']['tabs']
            self.assertEqual(tab['root'], row['target'])
        current, = json.loads(self.gx('list'))
        self.assertEqual(current['pid'], row['pid'])
        self.assertEqual(current['grants'], row['grants'])
        self.assertEqual(current['target']['pane'], pane)
        self.shutdown('gentrix-node')
        self.shutdown('gentrix-keeper')
        refuse(boot, keeper, 'original keeper unavailable')

    def test_offline_first_launch_and_replace(self):
        for family in (socket.AF_INET, socket.AF_INET6):
            with self.assertRaises(PermissionError):
                socket.socket(family)
        with ThreadPoolExecutor(4) as workers:
            hosts = set(workers.map(lambda _: self.gx('start'), range(4)))
        self.assertEqual(len(hosts), 1)
        self.assertEqual(self.gx('list'), '[]')
        pane = self.gx('open', '--', '/bin/cat')
        initial, = json.loads(self.gx('list'))
        self.assertEqual(initial['target']['instance'], json.loads(hosts.pop()))
        self.shutdown('gentrix-node')
        self.assertEqual(json.loads(self.gx('start')), initial['target']['instance'])
        self.assertEqual(json.loads(self.gx('list'))[0]['pid'], initial['pid'])
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(3)
            s.connect(str(self.home / 'gentrix/gentrix-node.sock'))
            data = json.dumps(dict(min=2,max=2,platform='linux',role='client',required=[],optional=[],
                                   limits=dict(control=1024,input=1,outstanding=1))).encode()
            s.sendall(len(data).to_bytes(4, 'big') + data)
            with s.makefile('rb') as stream:
                self.assertEqual(json.loads(stream.read(int.from_bytes(stream.read(4), 'big'))),
                                 {'refused':'unsupported'})
        self.install('desktop')
        for _ in range(2):
            with sp.Popen([self.root / 'bin/gentrix-qt', pane], cwd=self.home, env=self.env) as app:
                try:
                    end = time.monotonic() + 5
                    while True:
                        row, = json.loads(self.gx('list'))
                        self.assertEqual(row['target'], initial['target'])
                        if row['grants']['writer']['owner'] is not None:
                            break
                        self.assertIsNone(app.poll())
                        self.assertLess(time.monotonic(), end)
                finally:
                    app.terminate()
                    app.wait(timeout=3)
            end = time.monotonic() + 5
            while json.loads(self.gx('list'))[0]['grants']['writer']['owner'] is not None:
                self.assertLess(time.monotonic(), end)
        self.assertIsNone(json.loads(self.gx('list'))[0]['exit'])


if __name__ == '__main__':
    offline()
    unittest.main(verbosity=2)
