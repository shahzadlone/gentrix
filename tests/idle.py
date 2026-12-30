"""Real Linux service and rescue processes. Run standalone: IP restrictions are inherited."""
from collections import Counter
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import time
import unittest

from package import offline
from runtime import LocalDesk, until


# An enabled schedstat file alone does not imply that nr_wakeups is counted.
def sched_enabled():
    try:
        return Path('/proc/sys/kernel/sched_schedstats').read_text().strip() == '1'
    except FileNotFoundError:
        return False


def memory(paths):
    totals = Counter()
    for proc in paths:
        with (proc / 'smaps_rollup').open() as src:
            for line in src:
                key, _, value = line.partition(':')
                if key in ('Rss', 'Pss', 'Private_Dirty', 'Shared_Dirty', 'Shared_Clean'):
                    totals[key] += int(value.split()[0])
    return dict(rssKiB=totals['Rss'], pssKiB=totals['Pss'], privateDirtyKiB=totals['Private_Dirty'],
                sharedKiB=totals['Shared_Clean'] + totals['Shared_Dirty'])


def counts(proc):
    return len(os.listdir(proc / 'fd')), len(os.listdir(proc / 'task'))


def counters(paths, wakeups):
    # Reject a changing thread set instead of subtracting unrelated counters.
    tids = set()
    totals = Counter(cpuNs=0, schedulerRuns=0, diskReadBytes=0, diskWriteBytes=0)
    for proc in paths:
        io = dict(line.split(': ') for line in (proc / 'io').read_text().splitlines())
        totals['diskReadBytes'] += int(io['read_bytes'])
        totals['diskWriteBytes'] += int(io['write_bytes'])
        for task in (proc / 'task').iterdir():
            tids.add(task.name)
            cpu, _, runs = map(int, (task / 'schedstat').read_text().split())
            totals['cpuNs'] += cpu
            totals['schedulerRuns'] += runs
            if wakeups:
                for line in (task / 'sched').read_text().splitlines():
                    name, _, value = line.partition(':')
                    if name.strip() == 'se.statistics.nr_wakeups':
                        totals['wakeups'] += int(value)
                        break
                else:
                    wakeups = False
    if not wakeups:
        totals.pop('wakeups', None)
    return time.monotonic_ns(), tids, totals


@unittest.skipUnless(__name__ == '__main__' and os.getenv('GENTRIX_TEST_IDLE') == '1', 'standalone procfs check')
class Idle(LocalDesk):
    def setUp(self):
        super().setUp()
        self.services = {'keeper': Path(f'/proc/{self.keeper.pid}'), 'node': Path(f'/proc/{self.node.pid}')}

    def open_job(self):
        # Exactly 151 line breaks and an unterminated marker on row 24.
        return self.cli('open', '--grid', '80x24', '--', '/bin/sh', '-c',
                        'i=0; while [ "$i" -lt 151 ]; do echo "fixed row $i"; i=$((i+1)); done; '
                        'printf idle-ready; exec /bin/cat')

    def prepared(self, panes):
        rows = json.loads(self.cli('list'))
        self.assertCountEqual([r['target']['pane'] for r in rows], panes)
        for row in rows:
            leader = Path(f"/proc/{row['pid']}/exe")
            end = time.monotonic() + 3
            while not leader.samefile('/bin/cat'):
                self.assertLess(time.monotonic(), end)
                time.sleep(.005)
            target = row['target']
            facts = self.retention(target)
            self.assertEqual(facts['historyRows'], 128)
            self.assertFalse(facts['historyGap'] or facts['alternate'] or facts['cachedFrame'])
        return rows

    def retention(self, target):
        return json.loads(self.cli('retention', target['pane'], '--target', json.dumps(target)))

    def evict(self, target):
        sample = self.retention(target)
        self.assertGreater(sample['encodedBytes'], 0)
        result = json.loads(self.cli('release-cache', target['pane'], sample['cachedFrame'], sample['evictions'],
                                     '--target', json.dumps(target)))
        self.assertEqual(result['encodedBytes'], sample['encodedBytes'])
        self.assertEqual(json.loads(self.cli('cache'))['encodedBytes'], 0)

    @contextmanager
    def viewers(self, pane, number):
        with ExitStack() as stack:
            readers = [self.attach(pane, '--read-only', cleanup=stack.callback) for _ in range(number)]
            for fd, _ in readers:
                until(fd, b'idle-ready')
            yield [Path(f'/proc/{proc.pid}') for _, proc in readers]
            for fd, proc in readers:
                os.write(fd, b'\x1d')
                self.assertEqual(proc.wait(timeout=3), 0)

    def service_counts(self):
        return {name: counts(proc) for name, proc in self.services.items()}

    def released(self, baseline):
        end = time.monotonic() + 2
        while (current := self.service_counts()) != baseline:
            if time.monotonic() >= end:
                self.fail(f'post-eviction descriptors or threads: {current} != {baseline}')
            time.sleep(.01)

    def measure(self, rows, viewers, phase='idle', step=None):
        groups = {name: [proc] for name, proc in self.services.items()}
        groups['children'] = [Path(f"/proc/{row['pid']}") for row in rows]
        if viewers:
            groups['viewers'] = viewers
        # Leave the actual timed interval free of RPCs and /proc memory walks.
        wakeups = sched_enabled()
        before = {name: counters(paths, wakeups) for name, paths in groups.items()}
        steps = 32 if step else 0
        start = time.monotonic()
        for i in range(steps):
            step(i)
            time.sleep(max(0, start + (i + 1) * .25 / steps - time.monotonic()))
        if not steps:
            time.sleep(.25)
        after = {name: counters(paths, wakeups) for name, paths in groups.items()}
        result = {}
        for name, paths in groups.items():
            start, threads, first = before[name]
            stop, final, last = after[name]
            self.assertEqual(threads, final, name)
            self.assertEqual(first.keys(), last.keys())
            delta = {key: last[key] - first[key] for key in first}
            self.assertTrue(all(v >= 0 for v in delta.values()))
            delta.setdefault('wakeups', None)
            result[name] = dict(memory(paths), **delta, intervalNs=stop - start, threads=len(threads),
                                descriptors=sum(len(os.listdir(proc / 'fd')) for proc in paths))
        print(json.dumps(dict(phase=phase, steps=steps, ptys=len(rows), viewers=len(viewers), historyRowsEach=128,
                              ipSockets='denied', processes=result)), flush=True)

    def test_directional_io(self):
        # Keep the same child, writer, geometry and history. The side pipes
        # drive output without PTY input and confirm input without PTY echo.
        for name in ('render', 'received'):
            os.mkfifo(self.root / name)
        drive, ack = [os.open(self.root / name, os.O_RDWR | os.O_NONBLOCK) for name in ('render', 'received')]
        self.addCleanup(os.close, drive)
        self.addCleanup(os.close, ack)
        pane = self.cli('open', '--grid', '80x24', '--', '/usr/bin/python3', '-c', r'''
import os, select, tty
tty.setraw(0)
render = os.open('render', os.O_RDONLY)
received = os.open('received', os.O_WRONLY)
os.write(1, b'fixed row\r\n' * 151 + b'idle-ready')
while True:
    for fd in select.select([0, render], [], [])[0]:
        c = os.read(fd, 1)
        if fd == 0:
            os.write(received, c)
        else:
            os.write(1, b'\rredraw-' + c + b'  ')
''')
        self.cli('wait-output', pane, '3', '--screen', 'idle-ready')
        before = self.status(pane)
        target = before['target']
        self.assertEqual(self.retention(target)['historyRows'], 128)
        self.evict(target)
        self.measure([before], [], 'raw-detached')
        fd, writer = self.attach(pane)
        until(fd, b'idle-ready')
        viewers = [Path(f'/proc/{writer.pid}')]
        def input_only(i):
            byte = bytes([65 + i])
            os.write(fd, byte)
            self.assertEqual(until(ack, byte), byte)
        def output_only(i):
            byte = bytes([65 + i])
            os.write(drive, byte)
            until(fd, b'redraw-' + byte)
        input_only(0)
        row = self.status(pane)
        self.assertEqual(row['frame'], before['frame'])
        quiet = self.retention(target)
        self.measure([row], viewers, 'raw-writer')
        self.measure([row], viewers, 'input-no-echo', input_only)
        self.assertEqual(self.status(pane), row)
        self.assertEqual(self.retention(target), quiet)
        self.measure([row], viewers, 'output-only', output_only)
        active = self.retention(target)
        self.assertEqual(int(active['parsed']) - int(quiet['parsed']), 32 * len(b'\rredraw-A  '))
        self.assertEqual(active['historyRows'], 128)
        self.assertFalse(active['historyGap'] or active['replyGap'])
        self.assertEqual(self.status(pane), dict(row, frame=active['frame']))
        os.write(fd, b'\x1d')
        self.assertEqual(writer.wait(timeout=3), 0)

    def test_idle_matrix(self):
        panes = []
        for count in (1, 10, 100):
            panes.extend(self.open_job() for _ in range(count - len(panes)))
            rows = self.prepared(panes)
            target = next(r['target'] for r in rows if r['target']['pane'] == panes[0])
            self.measure(rows, [])
            baseline = self.service_counts()
            for n in (1, 4):
                with self.viewers(panes[0], n) as readers:
                    self.measure(rows, readers)
                self.evict(target)
                self.released(baseline)
            self.assertEqual(json.loads(self.cli('list')), rows)

    def test_viewer_cycles(self):
        pane = self.open_job()
        row, = self.prepared([pane])
        target = row['target']
        cold = self.retention(target)
        # Warm thread-local and cache machinery before comparing resource counts.
        with self.viewers(pane, 1):
            pass
        self.evict(target)
        self.assertEqual(self.status(pane), row)
        baseline = self.service_counts()
        for cycles in range(0, 101, 10):
            if cycles:
                for _ in range(10):
                    with self.viewers(pane, 1):
                        pass
                self.evict(target)
            current = self.retention(target)
            self.assertEqual(current, dict(cold, evictions=str(1 + cycles // 10)))
            self.assertEqual(self.status(pane), row)
            self.released(baseline)
            report = {name: dict(memory([proc]), descriptors=baseline[name][0], threads=baseline[name][1])
                      for name, proc in self.services.items()}
            print(json.dumps(dict(cycles=cycles, evictions=int(current['evictions']), processes=report)), flush=True)


if __name__ == '__main__':
    if os.getenv('GENTRIX_TEST_IDLE') == '1':
        offline()
    unittest.main()
