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

        os.write(release, b'done\n')
        self.cli('send', pane, data=b'output\n')
        self.cli('wait', pane, '3')
        ended = json.loads(self.cli('jobs', pane))
        self.assertEqual(ended['status']['exit'], 23)
        self.assertTrue(ended['status']['eof'])
        self.assertEqual(ended['processes'], [])
        self.assertIn('retained-output', self.cli('capture', pane))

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
        os.write(release, b'done\n')
        self.cli('wait', pane, '3')
        self.assertIn('after-leader', self.cli('capture', pane))


if __name__ == '__main__':
    unittest.main(verbosity=2)
