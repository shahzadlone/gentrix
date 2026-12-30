"""Explicit foreground builds, never real memory exhaustion or host policy changes."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import select
import signal
import subprocess as sp
import unittest

from runtime import BIN, LocalDesk, stop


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

    def test_gate_is_shared_volatile_versioned_and_independent_of_disk(self):
        from events import Events
        pane = self.cli('open', '--', '/bin/cat')
        before = self.status(pane)
        instance = before['target']['instance']
        guard = ('--instance', instance['boot'], instance['keeper'])
        old = Events.connect(self, ['run.pressure', 'pressure.follow'])
        prior = old(follow_pressure={'instance': instance})['pressure_alerts']
        self.assertNotIn('builds', prior)
        peer = Events.connect(self, ['build.gate'])
        self.assertEqual(peer(build_gate={'instance': instance, 'change': {'expected': '0', 'deferred': True}}),
                         {'refused': 'denied'})
        self.cli('build-gate', 'defer', '00', *guard, failure='Gentrix · local runtime')
        initial = json.loads(self.cli('build-gate', *guard))
        self.assertEqual(initial, {'instance': instance, 'builds': {'revision': '0', 'deferred': False}})
        self.assertEqual(json.loads(self.cli('build-gate', 'allow', '0', *guard)), initial)
        (self.root / 'state/gentrix/layouts').chmod(0o750)
        self.cli('saved', failure='StorageBlocked')
        with ThreadPoolExecutor(2) as pool:
            def change(_):
                return sp.run([BIN / 'gentrix', 'build-gate', 'defer', '0', *guard],
                              capture_output=True, env=self.env, cwd=self.root, timeout=5)
            results = list(pool.map(change, range(2)))
        self.assertCountEqual([r.returncode for r in results], [0, 1])
        self.assertIn(b'Conflict', next(r.stderr for r in results if r.returncode))
        snapshot = json.loads(self.cli('pressure', '--alerts', '--after', prior['revision'], *guard))
        self.assertEqual(snapshot['builds'], {'revision': '1', 'deferred': True})
        self.assertNotIn('builds', old(follow_pressure={'instance': instance})['pressure_alerts'])
        self.cli('build-gate', 'allow', '0', *guard, failure='Conflict')
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('build-gate'))['builds'], snapshot['builds'])
        allowed = json.loads(self.cli('build-gate', 'allow', '1', *guard))
        self.assertEqual(allowed['builds'], {'revision': '2', 'deferred': False})
        self.assertEqual(self.status(pane), before)
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        self.cli('build-gate', 'defer', '2', *guard, failure='Stale')
        self.assertEqual(json.loads(self.cli('build-gate'))['builds'], initial['builds'])

    def task(self, bus):
        (self.root / 'caller.py').write_text('''
import json, os, subprocess, sys
from pathlib import Path
assert os.environ['GENTRIX_TASK'].startswith('task:')
original = Path('/proc/self/cgroup').read_text()
print('caller-ready', flush=True)
for number, line in enumerate(sys.stdin):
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
    print('answered-' + str(number), flush=True)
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

    def submit(self, pane, args, number=0):
        self.cli('send', pane, data=(json.dumps(args) + '\n').encode())
        self.cli('wait-output', pane, '4', '--screen', f'answered-{number}')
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
        rc, _, error = self.submit(pane, ['--placed', before['target']['run'], 'a' * 32, '0'], 1)
        self.assertNotEqual(rc, 0)
        self.assertIn('no exclusive placement', error)
        self.assertFalse((self.root / 'ran').exists())
        self.returned(pane, before)

    def managed_task(self):
        # systemd-run --user connects directly to the manager socket.
        # Keep Gentrix's runtime and service locks inside this fixture.
        manager = self.root / 'systemd'
        manager.mkdir(mode=0o700)
        (manager / 'private').symlink_to(Path(os.environ['XDG_RUNTIME_DIR']) / 'systemd/private')
        return self.task(os.environ['DBUS_SESSION_BUS_ADDRESS'])

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_SYSTEMD') == '1', 'needs a live user systemd manager')
    def test_loss_of_whole_build_scope_keeps_caller_and_neighbor_interactive(self):
        pane, before = self.managed_task()
        other = self.cli('open', '--', '/usr/bin/python3', '-c',
                         'print("neighbor-ready", flush=True); print(input()[::-1], flush=True); input()')
        self.cli('wait-output', other, '3', '--screen', 'neighbor-ready')
        neighbor = self.status(other)
        # Both descendants time out on their own even if a precondition fails.
        (self.root / 'payload.py').write_text('''
import os, time
from pathlib import Path
if os.fork() == 0:
    Path('members').write_text(f'{os.getppid()} {os.getpid()}')
    with open('/dev/tty', 'w') as tty:
        print('scope-ready', file=tty)
time.sleep(15)
''')
        self.cli('send', pane, data=b'[]\n')
        self.cli('wait-output', pane, '4', '--screen', 'scope-ready')
        builder, child = map(int, (self.root / 'members').read_text().split())
        tree = json.loads(self.cli('jobs', pane, '--resources'))
        self.assertEqual({p['pid']: p['parent'] for p in tree['processes']},
                         {before['pid']: self.keeper.pid, builder: before['pid'], child: builder})
        fds = []
        for pid in (builder, child):
            fd = os.pidfd_open(pid)
            self.addCleanup(os.close, fd)
            fds.append(fd)
        def group(pid):
            return Path(f'/proc/{pid}/cgroup').read_text().strip().removeprefix('0::')
        scope = group(builder)
        self.assertRegex(scope, r'^/.*/gentrix\.slice/gentrix-build-' + before['target']['run'] + r'-[a-f0-9]{32}\.scope$')
        self.assertEqual(scope, group(child))
        for pid in (before['pid'], neighbor['pid'], self.keeper.pid, self.node.pid, os.getpid()):
            self.assertNotEqual(scope, group(pid))
        leaf = Path('/sys/fs/cgroup' + scope)
        self.assertEqual((leaf / 'memory.max').read_text().strip(), str(96 << 20))
        self.assertEqual((leaf / 'cgroup.stat').read_text().splitlines()[0], 'nr_descendants 0')
        self.assertEqual(set(map(int, (leaf / 'cgroup.procs').read_text().split())), {builder, child})
        self.assertFalse(select.select(fds, [], [], 0)[0])
        # Only this fresh run's disposable scope, never a slice or a pattern.
        sp.run(['systemctl', '--user', 'kill', '--kill-whom=all', '--signal=SIGKILL', leaf.name],
               check=True, timeout=3)
        self.cli('wait-output', pane, '4', '--screen', 'answered-0')
        for fd in fds:
            self.assertEqual(select.select([fd], [], [], 1)[0], [fd])
        code, _, report = json.loads((self.root / 'result').read_text())
        self.assertEqual(code, -signal.SIGKILL)
        self.assertNotIn('oom', report.lower())
        self.returned(pane, before)
        self.cli('send', other, data=b'neighbor survived\n')
        self.cli('wait-output', other, '3', '--screen', 'devivrus robhgien')
        after = self.status(other)
        self.assertEqual((after['target'], after['pid'], after['exit']), (neighbor['target'], neighbor['pid'], None))

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_SYSTEMD') == '1', 'needs a live user systemd manager')
    def test_failed_capped_build_and_descendant_leave_origin_interactive(self):
        pane, before = self.managed_task()
        origin = Path(f"/proc/{before['pid']}/cgroup").read_text().strip()
        owner = Path(f'/proc/{self.keeper.pid}/cgroup').read_text().strip()
        instance = before['target']['instance']
        guard = ('--instance', instance['boot'], instance['keeper'])
        self.cli('build-gate', 'defer', '0', *guard)
        rc, _, report = self.submit(pane, [])
        self.assertNotEqual(rc, 0)
        self.assertIn('Nothing queued', report)
        self.cli('build-gate', 'allow', '1', *guard)
        self.assertFalse((self.root / 'ran').exists())
        rc, output, report = self.submit(pane, [], 1)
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
