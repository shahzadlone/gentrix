"""Whole-tab lifecycle on real PTYs. No synthetic keeper clocks or test endpoints."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import pty
import subprocess as sp
import time
import unittest

from runtime import BIN, LocalDesk, OP, stop, until


class Layout(LocalDesk):
    def tabs(self, name='tabs'):
        return json.loads(self.cli(name))['layout']['tabs']

    def test_clean_desk_once_and_no_cold_relaunch(self):
        with ThreadPoolExecutor(4) as workers:
            list(workers.map(lambda _: self.cli('desk'), range(4)))
        tab, = self.tabs()
        row, = json.loads(self.cli('list'))
        self.assertEqual(row['target'], tab['root'])
        self.assertEqual(json.loads(self.cli('desk'))['layout']['tabs'], [tab])
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        cold = json.loads(self.cli('desk'))
        self.assertEqual(cold['layout']['tabs'], [])
        self.assertEqual(cold['interrupted']['layout']['tabs'], [tab])
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_no_host_substitution_on_unavailable_startup(self):
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        path.write_text('schema=1\n[workspace]\nenvironment="Bay"\n')
        self.cli('desk', failure='not supported')
        self.assertEqual(json.loads(self.cli('list')), [])
        path.write_text('schema=1\n[workspace]\nstartup="Plain shell"\nenvironment="Host"\n')
        self.cli('desk')
        self.assertEqual(len(self.tabs()), 1)

    def test_split_park_restart_recover(self):
        left = self.cli('open', '--', '/bin/sh', '-i')
        args = ('split', left, 'right', '1', '--operation', OP, '--', '/bin/sh', '-c',
                'echo once >> launches; read dummy < pulse; echo live; exec cat')
        os.mkfifo(self.root / 'pulse')
        right = self.cli(*args)
        self.assertEqual(self.cli(*args), right)
        self.cli('split', left, 'below', '1', '--', '/bin/true', failure='Stale')
        tab, = self.tabs()
        self.assertEqual(tab['revision'], '2')
        split, = tab['splits']
        self.assertEqual((split['anchor'], split['side'], split['target']['pane']), (left, 'right', right))
        self.assertEqual((self.root / 'launches').read_text(), 'once\n')
        original = self.status(left)
        self.cli('send', left, data=b'echo $$ mid')
        fd, writer = self.attach(right)
        until(fd, b'\x1b[?1049h')
        self.cli('park', tab['id'], '2', failure='Conflict')
        os.write(fd, b'\x1d')
        self.assertEqual(writer.wait(timeout=3), 0)
        park = ('park', tab['id'], '2', '--operation', '2' * 32)
        record = json.loads(self.cli(*park))['changed']
        hold = record['hold']
        self.assertEqual(hold['seconds'], 600)
        self.assertEqual(int(hold['deadlineMs'])-int(hold['acceptedMs']), 600_000)
        self.assertEqual(self.tabs('parked')[0]['hold'], hold)
        stop(self.node)
        with (self.root / 'pulse').open('w') as pulse:
            pulse.write('continue\n')
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli(*park))['changed'], record)
        self.assertEqual(json.loads(self.cli('saved'))['checkpoint']['layout']['tabs'], self.tabs())
        self.assertIn('live', self.cli('capture', right))
        self.cli('send', left, data=b'wrong', failure='Busy')
        self.cli('resize', right, '90', '30', failure='Busy')
        self.cli('recover', tab['id'], '3', OP, failure='Conflict')
        self.cli('recover', tab['id'], '3', hold['operation'])
        self.assertEqual(self.tabs('parked'), [])
        self.cli('send', left, data=b'point > result; exit 17\n')
        self.assertEqual(json.loads(self.cli('wait', left, '3'))['exit'], 17)
        self.assertEqual((self.root / 'result').read_text(), f"{original['pid']} midpoint\n")
        self.cli('send', right, data=b'writing\n')
        self.assertEqual(len(json.loads(self.cli('list'))), 2)

    def test_park_review_preserves_writers_and_private_input(self):
        left = self.cli('open', '--', '/usr/bin/python3', '-c', '''
import os, subprocess
os.environ['SECRET'] = 'private-env'
with subprocess.Popen(['/bin/sleep', '60']) as child:
    print('ready', flush=True)
    child.wait()
''', 'private-arg')
        right = self.cli('split', left, 'below', '1', '--', '/bin/sh', '-c', 'exit 23')
        self.cli('wait', right, '3')
        tab, = self.tabs()
        fd, _ = self.attach(left)
        until(fd, b'ready')
        os.write(fd, b'private-draft')
        until(fd, b'private-draft')
        before = self.status(left)
        self.assertIsNotNone(before['grants']['writer']['owner'])
        raw = self.cli('park-review', tab['id'], '2')
        self.assertNotIn('private-', raw)
        self.assertNotIn(before['grants']['writer']['owner'], raw)
        review = json.loads(raw)
        self.assertEqual((review['tab'], review['revision']), (tab['id'], '2'))
        live, exited = review['members']
        self.assertEqual((live['pane'], live['pid'], live['writer']), (left, before['pid'], True))
        self.assertEqual(live['program'], os.path.basename(os.readlink(f"/proc/{before['pid']}/exe")))
        self.assertFalse(live['incomplete'])
        self.assertEqual(live['descendants'], 1)
        child, = live['children']
        self.assertEqual(child['program'], 'sleep')
        self.assertEqual((exited['pane'], exited['exit']), (right, 23))
        self.assertIsNone(exited['program'])
        self.assertEqual(self.tabs(), [tab])
        self.assertEqual(self.status(left)['grants'], before['grants'])
        os.write(fd, b'-continued')
        until(fd, b'private-draft-continued')

    def test_park_review_requires_current_visible_tab_and_profile(self):
        pane = self.cli('open', '--', '/bin/cat')
        tab = self.tabs()[0]['id']
        self.cli('split', pane, 'right', '1', '--', '/bin/cat')
        self.cli('park-review', tab, '1', failure='Stale')
        self.cli('park-review', 'f' * 32, '2', failure='unknown tab')
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        path.write_text('schema=2\n')
        self.cli('park-review', tab, '2', failure='check the profile')
        path.unlink()
        source = b'schema=1\n[navigation]\npark_seconds=77\n'
        plan = json.loads(self.cli('config', 'plan', '-', data=source))['plan']
        self.cli('config', 'apply', '-', plan, data=source)
        path.write_text('schema=2\n')
        fallback = sp.run([BIN / 'gentrix', 'park-review', tab, '2'], capture_output=True,
                          env=self.env, cwd=self.root, check=True, timeout=10)
        self.assertIn(b'last approved', fallback.stderr)
        self.assertEqual(json.loads(fallback.stdout)['seconds'], 77)
        path.write_text('schema=1\n[navigation]\npark_seconds="unlimited"\n')
        self.assertIsNone(json.loads(self.cli('park-review', tab, '2'))['seconds'])
        self.cli('park', tab, '2', '2m')
        self.cli('park-review', tab, '3', failure='already parked')

    def test_park_review_does_not_release_size_or_clear_interrupted_paste(self):
        from events import Events

        pane = self.cli('open', '--', '/usr/bin/python3', '-c', r'''
import os, signal, tty
tty.setraw(0)
os.write(1, b'\x1b[?2004h\x1b[6n')
while os.read(0, 1) != b'R': pass
print('ready', flush=True)
signal.pause()
''')
        tab, = self.tabs()
        fd, _ = self.attach(pane, '--read-only')
        until(fd, b'ready')
        rpc = Events.connect(self, ['view.attach', 'terminal.resize'])
        view = rpc(attach=dict(target=tab['root']))['attached']['view']
        rpc(grant=dict(view=view, right='size', expected='0'))
        self.cli('park-review', tab['id'], '1', failure='size control')
        self.assertEqual(self.status(pane)['grants']['size']['owner'], view)
        rpc(detach=dict(view=view))
        self.cli('paste', pane, '--bracketed', data=b'x' * 65536, failure='paste stopped after')
        receipt = self.cli('paste-status', pane)
        self.cli('park-review', tab['id'], '1', failure='interrupted paste')
        self.assertEqual(self.cli('paste-status', pane), receipt)
        self.assertEqual(self.tabs(), [tab])

    def test_custom_profile_and_cold_evidence(self):
        self.assertEqual(json.loads(self.cli('saved'))['evidence'], 'absent')
        pane = self.cli('open', '--', '/bin/cat')
        tab = self.tabs()[0]['id']
        path = self.root / '.config/gentrix/gentrix.toml'
        path.parent.mkdir(parents=True)
        path.write_text('schema=1\n[navigation]\npark_seconds="unlimited"\n')
        self.cli('park', tab, '1')
        first = self.tabs()[0]['hold']
        self.assertIsNone(first['deadlineMs'])
        path.write_text('schema=1\n[navigation]\npark_seconds=15\n')
        self.assertEqual(self.tabs()[0]['hold'], first)
        self.cli('recover', tab, '2', first['operation'])
        for bad in ('0','2147483648','3.5','-1','1193047h'):
            self.cli('park',tab,'3',bad,failure='expected')
        for revision, options, seconds in [(3,['2h'],7200),(5,['5m'],300),(7,[],15),(9,['2147483647'],2147483647)]:
            self.cli('park',tab,str(revision),*options)
            hold = self.tabs()[0]['hold']
            self.assertEqual(hold['seconds'], seconds)
            self.cli('recover',tab,str(revision+1),hold['operation'])
        self.cli('park', tab, '11', '1s')
        last = self.tabs()[0]
        self.cli('recover', tab, '12', first['operation'], failure='Conflict')
        time.sleep(1.01)
        self.assertEqual(json.loads(self.cli('parked'))['needsReview'], [tab])
        self.assertIsNone(self.status(pane)['exit'])
        stop(self.node)
        stop(self.keeper)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        self.assertEqual(self.tabs(), [])
        saved = json.loads(self.cli('saved'))
        self.assertEqual(saved['evidence'], 'interrupted')
        self.assertTrue(saved['readOnly'])
        self.assertEqual(saved['checkpoint']['layout']['tabs'], [last])
        self.cli('inspect', last['hold']['operation'], failure='Stale')
        self.assertEqual(json.loads(self.cli('list')), [])

    def review(self, tab, hold, prompt=b'[Cancel]'):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        proc = sp.Popen([BIN / 'gentrix', 'end', tab['id'], tab['revision'], hold],
                        stdin=slave, stderr=slave, stdout=sp.PIPE, env=self.env, cwd=self.root)
        os.close(slave)
        self.addCleanup(stop, proc)
        message = until(master, prompt)
        return master, proc, message

    def test_end_is_reviewed_and_signal_is_not_exit(self):
        left = self.cli('open', '--', '/bin/cat')
        right = self.cli('split', left, 'below', '1', '--', '/bin/sh', '-c', 'echo final; exit 23')
        self.cli('wait', right, '3')
        tab, = self.tabs()
        self.cli('park', tab['id'], '2', 'unlimited')
        tab, = self.tabs()
        hold = tab['hold']['operation']
        confirm = f"end {tab['id']}\n".encode()
        self.cli('end', tab['id'], '3', hold, data=confirm, failure='interactive')
        fd, proc, msg = self.review(tab, hold)
        self.assertIn(left.encode(), msg)
        self.assertIn(right.encode(), msg)
        os.write(fd, b'\n')
        self.assertNotEqual(proc.wait(timeout=4), 0)
        self.assertIsNone(self.status(left)['exit'])
        fd, proc, _ = self.review(tab, hold)
        self.cli('recover', tab['id'], '3', hold)
        os.write(fd, confirm)
        self.assertNotEqual(proc.wait(timeout=4), 0)
        self.assertIsNone(self.status(left)['exit'])
        self.cli('park', tab['id'], '4', 'unlimited')
        tab, = self.tabs()
        fd, proc, _ = self.review(tab, tab['hold']['operation'])
        watcher = sp.Popen([BIN / 'gentrix', 'wait-close', tab['id'], '4'], stdout=sp.PIPE, cwd=self.root, env=self.env)
        self.addCleanup(stop, watcher)
        os.write(fd, confirm)
        out, _ = proc.communicate(timeout=5)
        closed, _ = watcher.communicate(timeout=5)
        self.assertEqual(watcher.returncode, 0)
        self.assertEqual(json.loads(closed), dict(tab=tab['id'], end=self.tabs()[0]['end']))
        self.assertEqual(self.cli('wait-close', tab['id'], '0'), closed.decode().strip())
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(out)['changed']['stops'],
                         [{'pane': left, 'state': 'requested'}, {'pane': right, 'state': 'exited'}])
        self.assertEqual(json.loads(self.cli('wait', left, '3'))['exit'], -15)
        self.assertEqual(self.status(right)['exit'], 23)
        self.assertEqual(self.cli('capture', right), 'final')
        self.assertEqual(self.tabs('parked'), [])
        self.cli('recover', tab['id'], '6', tab['hold']['operation'], failure='Exited')

    def test_new_descendant_blocks_all_members(self):
        left = self.cli('open', '--', '/bin/cat')
        os.mkfifo(self.root / 'trigger')
        right = self.cli('split', left, 'left', '1', '--', '/bin/sh', '-c',
                         'read start < trigger; sleep 30 & echo child-ready; wait')
        tab, = self.tabs()
        self.cli('park', tab['id'], '2')
        tab, = self.tabs()
        hold = tab['hold']['operation']
        fd, proc, _ = self.review(tab, hold)
        watcher, _ = self.attach(right, '--read-only')
        with (self.root / 'trigger').open('w') as trigger:
            trigger.write('go\n')
        until(watcher, b'child-ready')
        os.write(fd, f"end {tab['id']}\n".encode())
        self.assertNotEqual(proc.wait(timeout=4), 0)
        _, denied, _ = self.review(tab, hold, b'review unavailable')
        self.assertNotEqual(denied.wait(timeout=4), 0)
        self.assertIsNone(self.status(left)['exit'])
        self.assertIsNone(self.status(right)['exit'])
        self.assertEqual(self.tabs('parked'), [tab])
        self.cli('recover', tab['id'], '3', hold)
        self.cli('send', left, data=b'still alive\n')

    def test_revision_race(self):
        self.cli('open', '--', '/bin/cat')
        tab = self.tabs()[0]['id']
        def park(n):
            try:
                return json.loads(self.cli('park',tab,'1','--operation',str(n)*32,'unlimited'))['changed']
            except AssertionError as e:
                self.assertRegex(str(e), 'Conflict|Stale')
                return None
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(park, (1,2)))
        winner, = [r for r in results if r]
        self.assertEqual(self.tabs()[0]['hold'], winner['hold'])
        self.assertEqual(self.tabs()[0]['revision'], '2')


if __name__ == '__main__':
    unittest.main(verbosity=2)
