"""Small Linux/Python 3.11+ design probes, not a multiplexer or a config loader."""
import errno
import hashlib
import json
import os
from pathlib import Path
import pty
import select
import socket
import subprocess
import tempfile
import tomllib
import unittest


EXAMPLE = Path(__file__).resolve().parents[1] / 'examples' / 'gentrix.toml'


def profile(text, places):
    """Measure portable equality separately from machine readiness."""
    data = tomllib.loads(text)
    if data['schema'] != 1 or data['preset'] != 'daily-1':
        raise ValueError('unsupported profile')
    routes = data['route']
    ids = {row['id'] for row in routes}
    if len(ids) != len(routes) or not ids.issuperset(data['navigation']['pinned']):
        raise ValueError('route identity')
    for layout in data['layout'].values():
        weights = layout['weights']
        if (len(layout['panes']) != len(weights) or sum(weights) != 100
                or any(type(w) is not int or w < 1 for w in weights)):
            raise ValueError('layout proportions')
    missing = []
    for route in routes:
        if route['layout'] not in data['layout']:
            raise ValueError('unresolved layout')
        # A place that exists without the exact workspace/entry pair isn't ready.
        target = (route['place'], route['workspace'], route['entry'])
        if target not in places:
            missing.append(route['id'])
    canonical = json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest(), missing


class Portability(unittest.TestCase):
    text = EXAMPLE.read_text(encoding='utf-8')
    studio = ('studio', 'atlas-checkout', 'gents')
    lab = ('lab', 'beacon-draft', 'omp')

    def test_same_profile_different_machine(self):
        first, unresolved = profile(self.text, {self.studio, self.lab})
        self.assertEqual(unresolved, [])
        other, unresolved = profile('# Laptop\n' + self.text, {self.studio})
        self.assertEqual(first, other)
        self.assertEqual(unresolved, ['beacon'])
        wrong = ('lab', 'beacon-draft', 'shell')
        self.assertEqual(profile(self.text, {wrong})[1], ['atlas', 'beacon'])
        print('daily-1 canonical SHA-256:', first)

    def test_order_is_intent(self):
        swapped = self.text.replace('["atlas", "beacon"]', '["beacon", "atlas"]')
        self.assertNotEqual(profile(self.text, set())[0], profile(swapped, set())[0])

    def test_refuse_inconsistent_snapshots(self):
        for key, replacement in [('schema = 1', 'schema = 2'), ('[62, 38]', '[62, 48]'),
                                 ('id = "beacon"', 'id = "atlas"'),
                                 ('layout = "build"', 'layout = "lost"')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                profile(self.text.replace(key, replacement), set())


class HostProbes(unittest.TestCase):
    def test_detach_view_keep_pty(self):
        # Supervisor retains the master while a disposable local viewer closes.
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        with tempfile.TemporaryDirectory() as root:
            child = subprocess.Popen(['/bin/sh', '-c',
                'printf "ready %s\\n" "$$"; read line; printf "%s: %s\\n" "$$" "$line" > receipt; printf "saved\\n"; read end'],
                stdin=slave, stdout=slave, stderr=slave, cwd=root, env={'PATH': '/usr/bin:/bin'})
            os.close(slave)
            try:
                with os.fdopen(os.dup(master), 'rb', buffering=0) as first:
                    self.assertTrue(select.select([first], [], [], 2)[0])
                    self.assertEqual(first.readline().strip(), f'ready {child.pid}'.encode())
                os.write(master, b'one edit\n')
                collected = bytearray()
                while b'saved' not in collected:
                    self.assertTrue(select.select([master], [], [], 2)[0])
                    collected.extend(os.read(master, 4096))
                self.assertEqual(Path(root, 'receipt').read_text(), f'{child.pid}: one edit\n')
                self.assertIsNone(child.poll())
                with os.fdopen(os.dup(master), 'wb', buffering=0) as second:
                    second.write(b'finish\n')
                self.assertEqual(child.wait(timeout=2), 0)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()

    def test_port_collision_preserves_original_listener(self):
        with socket.socket() as original, socket.socket() as other:
            original.bind(('127.0.0.1', 0))
            original.listen(1)
            address = original.getsockname()
            with self.assertRaises(OSError) as conflict:
                other.bind(address)
            self.assertEqual(conflict.exception.errno, errno.EADDRINUSE)
            other.bind(('127.0.0.1', 0))
            self.assertNotEqual(other.getsockname(), address)
            self.assertEqual(original.getsockname(), address)

    def test_worktrees_separate_files_share_registry(self):
        with tempfile.TemporaryDirectory() as root:
            def git(*args):
                return subprocess.run(['git', *args], cwd=root, check=True,
                    env={'PATH': '/usr/bin:/bin', 'HOME': root, 'GIT_CONFIG_NOSYSTEM': '1'},
                    capture_output=True, text=True).stdout
            git('init', '-b', 'main', 'project')
            source = Path(root, 'project', 'note')
            source.write_text('base')
            before = git('-C', 'project', 'status', '--porcelain')
            for branch in ['red', 'blue']:
                git('-C', 'project', 'worktree', 'add', '--orphan', '-b', branch, '../' + branch)
                Path(root, branch, 'note').write_text(branch)
            self.assertEqual(source.read_text(), 'base')
            self.assertEqual(Path(root, 'red', 'note').read_text(), 'red')
            self.assertEqual(Path(root, 'blue', 'note').read_text(), 'blue')
            self.assertEqual(git('-C', 'project', 'status', '--porcelain'), before)
            self.assertIn('refs/heads/red', git('-C', 'blue', 'worktree', 'list', '--porcelain'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
