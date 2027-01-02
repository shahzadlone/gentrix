"""Explicit foreground builds, never real memory exhaustion or host policy changes."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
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
        self.cli('build-gate', 'defer', '0', failure='Gentrix · local runtime')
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

    def task(self, bus, high=64):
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
    result = subprocess.run([sys.argv[1], 'build', *args, sys.argv[3], '96', '0', '--',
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
        pane = self.cli('open', '--', '/usr/bin/python3', 'caller.py', BIN / 'gentrix', bus, str(high))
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

    def managed_task(self, high=64):
        # systemd-run --user connects directly to the manager socket.
        # Keep Gentrix's runtime and service locks inside this fixture.
        manager = self.root / 'systemd'
        manager.mkdir(mode=0o700)
        (manager / 'private').symlink_to(Path(os.environ['XDG_RUNTIME_DIR']) / 'systemd/private')
        return self.task(os.environ['DBUS_SESSION_BUS_ADDRESS'], high)

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_SYSTEMD') == '1', 'needs a live user systemd manager')
    def test_loss_of_whole_build_scope_keeps_caller_and_neighbor_interactive(self):
        pane, before = self.managed_task()
        space = self.cli('space-new', 'Neighbor')
        other = self.cli('open', '--space', space, '--', '/usr/bin/python3', '-c',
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
        from events import Events
        legacy = Events.connect(self, ['run.memory'])
        self.assertNotIn('builds', legacy(memory={'target': before['target']})['memory'])
        raw = self.cli('memory', pane)
        for private in (scope, 'payload.py', '$HOME', str(self.root), 'gentrix.slice'):
            self.assertNotIn(private, raw)
        build, = json.loads(raw)['builds']
        stat = leaf.stat()
        origin = dict(build=leaf.stem.split('-')[-1], run=before['target']['run'],
                      device=str(stat.st_dev), inode=str(stat.st_ino),
                      requested=dict(high=str(64 << 20), max=str(96 << 20), swap='0'))
        self.assertEqual(build['origin'], origin)
        level = build['groups'][0]
        self.assertEqual(level['inode'], origin['inode'])
        self.assertGreater(int(level['currentBytes']), 0)
        self.assertEqual(level['max'], {'bytes': origin['requested']['max']})
        self.assertEqual(level['swapMax'], {'bytes': '0'})
        self.assertEqual(json.loads(self.cli('memory', other))['builds'], [])
        peer = Events.connect(self, ['build.track'])
        self.assertEqual(peer(admit_build=dict(pid=builder, target=before['target'], origin=origin, expected='0')),
                         {'refused': 'denied'})
        stop(self.node)
        self.node = self.service('gentrix-node')
        again, = json.loads(self.cli('resources'))['memory']['builds']
        self.assertEqual(again['origin'], origin)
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
        self.assertEqual(json.loads(self.cli('memory'))['builds'], [])
        self.returned(pane, before)
        self.cli('send', other, data=b'neighbor survived\n')
        self.cli('wait-output', other, '3', '--screen', 'devivrus robhgien')
        after = self.status(other)
        self.assertEqual((after['target'], after['pid'], after['exit']), (neighbor['target'], neighbor['pid'], None))

    @contextmanager
    def sampled_build(self, high):
        pane, before = self.managed_task(high)
        os.mkfifo(self.root / 'finish')
        # Hold the tiny test scope just below memory.high. Going over
        # would throttle page faults and make startup timing host dependent.
        (self.root / 'payload.py').write_text('''
import os, select
from pathlib import Path
fd = os.open('finish', os.O_RDWR)
scope = Path('/proc/self/cgroup').read_text().strip().split('::', 1)[1]
leaf = Path('/sys/fs/cgroup' + scope)
high = int((leaf / 'memory.high').read_text())
with open('/dev/tty', 'w') as tty:
    print('sample-build', file=tty)
if high == 16 << 20:
    # Startup charges can drop as the launcher is reclaimed. Keep the
    # signal present through dwell, even if a CPU's charge stock drains.
    held, remaining = [], high
    for _ in range(50):
        if Path('release-charge').exists():
            held.clear()
            assert select.select([fd], [], [], 15)[0]
            break
        used = int((leaf / 'memory.current').read_text())
        if used < high * 96 // 100:
            amount = min(remaining, high * 98 // 100 - used)
            held.append(bytearray(amount))
            remaining -= amount
        if select.select([fd], [], [], .5)[0]:
            break
    else:
        raise SystemExit('scope inspection timed out')
else:
    assert select.select([fd], [], [], 25)[0]
''')
        self.cli('send', pane, data=b'[]\n')
        self.cli('wait-output', pane, '4', '--screen', 'sample-build')
        build, = json.loads(self.cli('memory', pane))['builds']
        try:
            yield pane, before, build
        finally:
            with open(os.open(self.root / 'finish', os.O_WRONLY | os.O_NONBLOCK), 'wb') as out:
                out.write(b'done')
        self.cli('wait-output', pane, '4', '--screen', 'answered-0')
        self.assertEqual(json.loads((self.root / 'result').read_text())[0], 0)
        self.returned(pane, before)

    def inspect_scope(self, command, high=64):
        env = dict(self.env, QT_QPA_PLATFORM='offscreen')
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        with self.sampled_build(high) as (pane, before, build):
            sp.run([BIN / 'gentrix-qt-test', command, json.dumps(before['target']), build['origin']['build']],
                   cwd=self.root, env=env, check=True, timeout=20)
            if command == '--build-warning':
                from events import Events
                legacy = Events.connect(self, ['run.pressure', 'pressure.follow', 'build.track'])
                self.assertNotIn('builds', legacy(pressure={'target': before['target']})['pressure'])
                snapshot = legacy(follow_pressure={'instance': before['target']['instance']})['pressure_alerts']
                self.assertNotIn(build['origin']['build'], json.dumps(snapshot))
                risk, = json.loads(self.cli('pressure', pane))['builds']
                self.assertEqual(risk['origin'], build['origin'])
                self.assertEqual(risk['groups'][0]['inode'], build['origin']['inode'])
                reasons = risk['groups'][0]['zone']['episode']['reasons']
                self.assertIn('high', [r['signal'] for r in reasons])

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_SYSTEMD') == os.environ.get('GENTRIX_TEST_ATSPI') == '1',
                         'needs user systemd, Xvfb and the Linux accessibility bridge')
    def test_pressure_speaks_once_without_exposing_the_build_or_stealing_input(self):
        from accessibility import run_reader
        draft = self.cli('open', '--', '/bin/cat')
        with self.sampled_build(16) as (_, before, build):
            run_reader(self, 'pressure', draft, str(BIN / 'gentrix'), build['origin']['inode'])
            self.assertEqual(json.loads(self.cli('build-gate'))['builds'], {'revision': '2', 'deferred': False})
            self.assertEqual(self.cli('capture', draft), 'ab')
            self.assertEqual(self.status(draft)['grants']['writer']['generation'], '1')
            current, = json.loads(self.cli('memory'))['builds']
            self.assertEqual(current['origin']['run'], before['target']['run'])

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_SYSTEMD') == '1' and (BIN / 'gentrix-qt-test').is_file(),
                         'needs a live user systemd manager and Qt test executable')
    def test_build_charge_tracks_the_exact_task_in_both_resource_views(self):
        other = self.cli('open', '--', '/bin/cat')
        prior = self.status(other)
        self.inspect_scope('--build-resources')
        self.assertEqual(self.status(other), prior)

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_SYSTEMD') == '1' and (BIN / 'gentrix-qt-test').is_file(),
                         'needs a live user systemd manager and Qt test executable')
    def test_build_pressure_offers_inspection_not_a_stop_of_the_caller(self):
        self.inspect_scope('--build-warning', high=16)

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_SYSTEMD') == '1', 'needs a live user systemd manager')
    def test_detached_descendant_keeps_the_charge_after_builder_exit(self):
        pane, before = self.managed_task()
        os.mkfifo(self.root / 'finish')
        (self.root / 'payload.py').write_text('''
import os, select
from pathlib import Path
if os.fork():
    os._exit(18)
fd = os.open('finish', os.O_RDWR)
Path('child').write_text(str(os.getpid()))
for stdio in (0, 1, 2):
    os.close(stdio)
select.select([fd], [], [], 12)
os._exit(0)
''')
        rc, _, report = self.submit(pane, [])
        self.assertEqual(rc, 18, report)
        pid = int((self.root / 'child').read_text())
        fd = os.pidfd_open(pid)
        self.addCleanup(os.close, fd)
        self.assertNotIn(pid, [p['pid'] for p in json.loads(self.cli('jobs', pane))['processes']])
        alive, = json.loads(self.cli('memory', pane))['builds']
        self.assertEqual(alive['origin']['run'], before['target']['run'])
        self.assertGreater(int(alive['groups'][0]['currentBytes']), 0)
        self.returned(pane, before)
        with open(os.open(self.root / 'finish', os.O_WRONLY | os.O_NONBLOCK), 'wb') as out:
            out.write(b'done')
        self.assertEqual(select.select([fd], [], [], 3)[0], [fd])
        self.assertEqual(json.loads(self.cli('memory', pane))['builds'], [])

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
        self.assertEqual(json.loads(self.cli('memory', pane))['builds'], [])
        self.returned(pane, before)


if __name__ == '__main__':
    unittest.main(verbosity=2)
