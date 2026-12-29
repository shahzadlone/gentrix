"""Observe Linux job control through the public CLI and independent child PIDs."""
import json
import os
from pathlib import Path
import time
import unittest

from runtime import LocalDesk, until


class Jobs(LocalDesk):
    def fifo(self, name):
        path = self.root / name
        os.mkfifo(path)
        fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, fd)
        return fd

    def test_shell_job_groups_and_private_arguments(self):
        background = self.fifo('background')
        foreground = self.fifo('foreground')
        release = self.fifo('release')
        # The foreground helper starts a grandchild from a non-leader thread.
        # Both helpers report their actual PIDs before blocking for input.
        (self.root / 'private-script.py').write_text(r'''
import os, subprocess, sys, threading
assert os.environ['SECRET'] == 'private-environment'
with open('/proc/self/comm', 'wb') as comm:
    comm.write(b'private)\n\xff')

def launch():
    with subprocess.Popen(['/bin/cat'], stdin=subprocess.PIPE) as child:
        with open('foreground', 'w') as ready:
            print(os.getpid(), child.pid, file=ready)
        child.communicate(('retained-' + input() + '\n').encode())

if sys.argv[1] == 'background':
    with open('background', 'w') as ready:
        print(os.getpid(), file=ready)
    input()
else:
    thread = threading.Thread(target=launch)
    thread.start()
    thread.join()
''')
        pane = self.cli('open', '--', '/bin/sh', '-i', '-c', '''
export SECRET=private-environment
/usr/bin/python3 private-script.py background private-argument < release & bg=$!
/usr/bin/python3 private-script.py foreground private-argument
wait "$bg"
exit 23
''')
        bg = int(until(background, b'\n'))
        fg, grandchild = map(int, until(foreground, b'\n').split())
        leader = self.status(pane)['pid']
        raw = self.cli('jobs', pane)
        self.assertNotIn('private', raw)
        self.assertNotIn(str(self.root), raw)
        tree = json.loads(raw)
        self.assertFalse(tree['incomplete'], tree)
        status = tree['status']
        self.assertEqual(status['target']['pane'], pane)
        self.assertEqual(status['pid'], leader)
        self.assertEqual(status['foreground'], os.getpgid(fg))
        self.assertNotEqual(status['foreground'], os.getpgid(bg))
        expected = {leader: self.keeper.pid, fg: leader, bg: leader, grandchild: fg}
        self.assertCountEqual([p['pid'] for p in tree['processes']], expected.keys())
        for process in tree['processes']:
            pid = process['pid']
            proc = Path('/proc') / str(pid)
            self.assertEqual(process['parent'], expected[pid])
            self.assertEqual(process['group'], os.getpgid(pid))
            self.assertEqual(process['session'], leader)
            self.assertEqual(process['executable'], (proc / 'exe').readlink().name)
            self.assertRegex(process['state'], '^[A-Za-z]$')
            ticks = (proc / 'stat').read_bytes().rsplit(b')', 1)[1].split()[19]
            self.assertEqual(process['startedTicks'], ticks.decode())

        self.assertNotIn('sample', tree)
        self.assertTrue(all('usage' not in p for p in tree['processes']))
        task = 'task:' + json.loads(self.cli('address', pane))['task']
        def counters(pid):
            fields = Path(f'/proc/{pid}/stat').read_bytes().rsplit(b')', 1)[1].split()
            return [int(fields[i]) for i in (11, 12, 21)]
        before = {pid: counters(pid) for pid in expected}
        start = time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1_000_000
        raw = self.cli('jobs', task, '--resources', '--target', json.dumps(status['target']))
        end = time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1_000_000
        self.assertNotIn('private', raw)
        self.assertNotIn(str(self.root), raw)
        resources = json.loads(raw)
        self.assertFalse(resources['incomplete'])
        sample = resources['sample']
        self.assertTrue(start <= int(sample['startMs']) <= int(sample['endMs']) <= end)
        self.assertEqual(sample['pageBytes'], os.sysconf('SC_PAGE_SIZE'))
        self.assertEqual(sample['ticksPerSecond'], os.sysconf('SC_CLK_TCK'))
        self.assertCountEqual([p['pid'] for p in resources['processes']], expected.keys())
        for process in resources['processes']:
            pid = process['pid']
            self.assertEqual(process['parent'], expected[pid])
            values = [int(process['usage'][k]) for k in ('userTicks', 'systemTicks', 'residentPages')]
            for low, observed, high in zip(before[pid], values, counters(pid)):
                self.assertLessEqual(min(low, high), observed)
                self.assertLessEqual(observed, max(low, high))
        self.assertEqual(self.status(pane)['grants'], status['grants'])
        wrong = dict(status['target'], occupant='2')
        self.cli('jobs', task, '--resources', '--target', json.dumps(wrong), failure='Stale')
        from events import Events
        rpc = Events.connect(self, ['run.resources'])
        self.assertEqual(rpc(resources={'target': wrong}), {'refused': 'stale'})
        self.assertEqual(rpc(resources={'target': status['target']})['processes']['status']['target'],
                         status['target'])

        other = self.cli('open', '--purpose', 'python3', '--', '/bin/cat')
        self.assertNotIn('processes', json.loads(self.cli('search', 'python3'))['results'][0])
        scan = json.loads(self.cli('processes', 'pYthON'))
        self.assertFalse(scan['limited'] or scan['incomplete'])
        self.assertEqual(scan['observed'], 5)
        self.assertNotIn('private', str(scan))
        self.assertNotIn(str(self.root), str(scan))
        group, = scan['results']
        self.assertEqual(group['target'], status['target'])
        self.assertEqual(group['foreground'], os.getpgid(fg))
        self.assertCountEqual([p['pid'] for p in group['processes']], [fg, bg])
        self.assertEqual(json.loads(self.cli('processes', 'private-argument'))['results'], [])
        self.assertEqual(json.loads(self.cli('processes', 'private-script.py'))['results'], [])
        both = json.loads(self.cli('processes', 'cat'))['results']
        self.assertCountEqual([hit['target']['pane'] for hit in both], [pane, other])
        only, = json.loads(self.cli('processes', str(grandchild)))['results']
        self.assertEqual(only['target'], status['target'])
        self.assertEqual(only['processes'][0]['pid'], grandchild)
        self.assertEqual(self.status(pane)['grants'], status['grants'])

        os.write(release, b'done\n')
        self.cli('send', pane, data=b'output\n')
        self.cli('wait', pane, '3')
        ended = json.loads(self.cli('jobs', pane))
        self.assertEqual(ended['status']['exit'], 23)
        self.assertTrue(ended['status']['eof'])
        self.assertEqual(ended['processes'], [])
        self.assertIn('retained-output', self.cli('capture', pane))
        after = json.loads(self.cli('jobs', pane, '--resources'))
        self.assertEqual(after['processes'], [])
        self.assertEqual(after['status']['exit'], 23)
        self.assertTrue(after['status']['eof'])
        self.assertFalse(after['incomplete'])
        self.assertFalse(json.loads(self.cli('processes', str(leader)))['results'])
        self.assertEqual(json.loads(self.cli('processes'))['observed'], 1)
        record = json.loads(self.cli('address', other))
        self.cli('park', record['tab'], '1', 'unlimited')
        held = self.status(other)
        owner = held['target']['instance']
        parked, = json.loads(self.cli('processes', 'cat', '--instance', owner['boot'], owner['keeper']))['results']
        self.assertTrue(parked['parked'])
        self.assertEqual(parked['target'], held['target'])
        self.cli('processes', '--instance', owner['boot'], '1' * 32, failure='Stale')
        self.assertEqual(self.status(other)['grants'], held['grants'])

    def test_resource_usage_tracks_work_not_an_unrelated_shell(self):
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', '''
import time
print("waiting", flush=True)
input()
memory = bytearray(16 * 1024 * 1024)
end = time.process_time() + 0.07
while time.process_time() < end:
    pass
print("sample now", flush=True)
input()
''')
        other = self.cli('open', '--', '/bin/cat')
        self.cli('wait-output', pane, '3', '--screen', 'waiting')
        def usage():
            data = json.loads(self.cli('jobs', pane, '--resources'))
            process, = data['processes']
            self.assertNotEqual(process['pid'], self.status(other)['pid'])
            return process['usage']
        first = usage()
        self.cli('send', pane, data=b'compute\n')
        self.cli('wait-output', pane, '3', '--screen', 'sample now')
        last = usage()
        cpu = sum(int(last[k]) - int(first[k]) for k in ('userTicks', 'systemTicks'))
        self.assertGreater(cpu, 0)
        pages = int(last['residentPages']) - int(first['residentPages'])
        self.assertGreater(pages * os.sysconf('SC_PAGE_SIZE'), 8 * 1024 * 1024)
        self.assertEqual(self.status(other)['grants']['writer']['generation'], '0')


    def test_reaped_leader_is_not_proof_of_an_empty_pty(self):
        release = self.fifo('release')
        pane = self.cli('open', '--', '/usr/bin/python3', '-c', '''
import os, signal
signal.signal(signal.SIGHUP, signal.SIG_IGN)
with open('release') as gate:
    if os.fork():
        os._exit(17)
    gate.readline()
    print('after-leader')
''')
        deadline = time.monotonic() + 5
        while True:
            tree = json.loads(self.cli('jobs', pane))
            if tree['status']['exit'] is not None:
                break
            self.assertLess(time.monotonic(), deadline, tree)
        self.assertEqual(tree['status']['exit'], 17)
        self.assertFalse(tree['status']['eof'])
        leader = json.loads(self.cli('wait', pane, '0', '--exit'))
        self.assertEqual((leader['exit'], leader['eof']), (17, False))
        self.cli('wait', pane, '0', failure='timed out')
        self.assertTrue(tree['incomplete'])
        self.assertEqual(tree['processes'], [])
        partial = json.loads(self.cli('jobs', pane, '--resources'))
        self.assertTrue(partial['incomplete'])
        self.assertEqual(partial['processes'], [])
        self.assertFalse(partial['status']['eof'])
        scan = json.loads(self.cli('processes'))
        self.assertTrue(scan['incomplete'])
        self.assertFalse(scan['results'])
        os.write(release, b'done\n')
        self.cli('wait', pane, '3')
        self.assertIn('after-leader', self.cli('capture', pane))


if __name__ == '__main__':
    unittest.main(verbosity=2)
