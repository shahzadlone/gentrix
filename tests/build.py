"""Explicit foreground builds, never real memory exhaustion or host policy changes."""
import json
import os
from pathlib import Path
import unittest

from runtime import BIN, LocalDesk


class Builds(LocalDesk):
    def test_invalid_budget_and_copied_task_never_launch(self):
        pane = self.cli('open', '--', '/bin/cat')
        task = json.loads(self.cli('address', pane))['task']
        cmd = ('--', '/bin/sh', '-c', 'touch ran')
        self.cli('build', '64', '96', '0', *cmd, failure='inside a live Gentrix task')
        self.env['GENTRIX_TASK'] = 'task:' + task
        for high, maximum, swap, error in [
            ('0', '96', '0', 'HIGH_MIB'), ('96', '96', '0', 'HIGH_MIB'),
            ('128', '96', '0', 'HIGH_MIB'), ('064', '96', '0', 'whole MiB'),
            ('64', '96', '-1', 'whole MiB'), ('64', '18446744073709551615', '0', 'whole MiB'),
        ]:
            self.cli('build', high, maximum, swap, *cmd, failure=error)
        self.cli('build', '64', '96', '0', *cmd, failure='terminal session')
        self.assertFalse((self.root / 'ran').exists())

    def task(self, bus):
        (self.root / 'caller.py').write_text('''
import json, os, subprocess, sys
from pathlib import Path
assert os.environ['GENTRIX_TASK'].startswith('task:')
original = Path('/proc/self/cgroup').read_text()
print('caller-ready', flush=True)
for line in sys.stdin:
    if line.startswith('proof'):
        assert Path('/proc/self/cgroup').read_text() == original
        Path('returned').write_text(line)
        print('caller-still-live', flush=True)
        continue
    args = json.loads(line)
    result = subprocess.run([sys.argv[1], 'build', *args, '64', '96', '0', '--',
                             '/usr/bin/python3', 'payload.py', '$HOME *', '', 'space and 雪'],
                            env=dict(os.environ, DBUS_SESSION_BUS_ADDRESS=sys.argv[2]), capture_output=True)
    Path('result').write_text(json.dumps([result.returncode, result.stdout.decode(), result.stderr.decode()]))
    print('answered-' + str(len(args)), flush=True)
''')
        (self.root / 'payload.py').write_text('''
import json, os, subprocess, sys
from pathlib import Path
scope = Path('/proc/self/cgroup').read_text().strip().split('::', 1)[1]
leaf = Path('/sys/fs/cgroup' + scope)
child = subprocess.check_output(['/bin/cat', '/proc/self/cgroup'], text=True).strip()
limits = [(leaf / name).read_text().strip() for name in ('memory.high', 'memory.max', 'memory.swap.max', 'memory.oom.group')]
with open('ran', 'a') as log:
    print(json.dumps([scope, child, limits, sys.argv[1:], os.environ['GENTRIX_TASK']]), file=log)
print('build output')
sys.exit(23)
''')
        pane = self.cli('open', '--', '/usr/bin/python3', 'caller.py', BIN / 'gentrix', bus)
        self.cli('wait-output', pane, '3', '--screen', 'caller-ready')
        return pane, self.status(pane)

    def submit(self, pane, args):
        self.cli('send', pane, data=(json.dumps(args) + '\n').encode())
        self.cli('wait-output', pane, '4', '--screen', f'answered-{len(args)}')
        return json.loads((self.root / 'result').read_text())

    def returned(self, pane, before):
        self.cli('send', pane, data=b'proof after build\n')
        self.cli('wait-output', pane, '3', '--screen', 'caller-still-live')
        self.assertEqual((self.root / 'returned').read_text(), 'proof after build\n')
        after = self.status(pane)
        self.assertEqual((after['target'], after['pid'], after['exit']), (before['target'], before['pid'], None))

    def test_missing_manager_and_unplaced_verifier_never_run_payload(self):
        pane, before = self.task('unix:path=' + str(self.root / 'missing'))
        rc, _, _ = self.submit(pane, [])
        self.assertNotEqual(rc, 0)
        rc, _, error = self.submit(pane, ['--placed', before['target']['run'], 'a' * 32])
        self.assertNotEqual(rc, 0)
        self.assertIn('no exclusive placement', error)
        self.assertFalse((self.root / 'ran').exists())
        self.returned(pane, before)

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_SYSTEMD') == '1', 'needs a live user systemd manager')
    def test_failed_capped_build_and_descendant_leave_origin_interactive(self):
        # systemd-run --user connects directly to the manager socket.
        # Keep Gentrix's runtime and service locks inside this fixture.
        manager = self.root / 'systemd'
        manager.mkdir(mode=0o700)
        (manager / 'private').symlink_to(Path(os.environ['XDG_RUNTIME_DIR']) / 'systemd/private')
        pane, before = self.task(os.environ['DBUS_SESSION_BUS_ADDRESS'])
        origin = Path(f"/proc/{before['pid']}/cgroup").read_text().strip()
        owner = Path(f'/proc/{self.keeper.pid}/cgroup').read_text().strip()
        rc, output, report = self.submit(pane, [])
        self.assertEqual(rc, 23, report)
        self.assertEqual(output, 'build output\n')
        self.assertIn('verified high/max/swap 64/96/0 MiB', report)
        self.assertNotIn('$HOME', report)
        scope, child, limits, args, task = json.loads((self.root / 'ran').read_text())
        self.assertEqual(task, 'task:' + json.loads(self.cli('address', pane))['task'])
        self.assertIn('/gentrix-build-' + before['target']['run'] + '-', scope)
        self.assertEqual(child, '0::' + scope)
        for other in [origin, owner]:
            self.assertNotEqual(child, other)
            self.assertFalse(child.startswith(other + '/'))
        self.assertEqual(limits, [str(64 << 20), str(96 << 20), '0', '1'])
        self.assertEqual(args, ['$HOME *', '', 'space and 雪'])
        self.returned(pane, before)


if __name__ == '__main__':
    unittest.main(verbosity=2)
