"""Loss of storage must not mean loss of a live terminal or a fresh install."""
import ctypes as c
import errno
import fcntl
import hashlib
import json
import os
import shutil
import subprocess as sp
import unittest

from runtime import BIN, LocalDesk, OP, stop, until


def no_space(*calls):
    # Kernel ENOSPC in this disposable node only. Do not fill a host
    # volume or alter the keeper, clients or parent runner.
    sec = c.CDLL('libseccomp.so.2')
    sec.seccomp_init.restype = c.c_void_p
    ctx = c.c_void_p(sec.seccomp_init(0x7fff0000))
    if not ctx.value:
        raise RuntimeError('cannot create filter')
    for name in calls:
        number = sec.seccomp_syscall_resolve_name(name)
        if sec.seccomp_rule_add(ctx, 0x50000 | errno.ENOSPC, number, 0):
            raise RuntimeError(f'cannot restrict {name!r}')
    if sec.seccomp_load(ctx):
        raise RuntimeError('cannot load filter')
    sec.seccomp_release(ctx)


class ReceiptDesk(LocalDesk):
    def restricted_node(self, *calls):
        self.node = sp.Popen([BIN / 'gentrix-node'], stdin=sp.DEVNULL, stdout=sp.PIPE,
                             cwd=self.root, env=self.env, preexec_fn=lambda: no_space(*calls))
        self.addCleanup(stop, self.node)
        until(self.node.stdout.fileno(), b'gentrix-node ready')

    def unreceipted(self, operation, *placement):
        prior = {job['target']['pane'] for job in json.loads(self.cli('list'))}
        stop(self.node)
        # Keep the previous sealed generation. The kernel rejects publishing
        # the replacement seal, after the child has crossed exec.
        self.restricted_node(b'rename')
        self.cli('open', '--operation', operation, *placement, '--purpose', 'private purpose', '--',
                 '/bin/sh', '-c', 'echo $$ >> launches; export PS1="recovery> "; exec /bin/sh -i',
                 failure='Unknown')
        self.assertEqual(json.loads(self.cli('storage')), {'storage': {'fault': 'full'}})
        self.cli('pending', failure='StorageBlocked')
        self.cli('inspect', operation, failure='StorageBlocked')
        running = json.loads(self.cli('list'))
        new, = (job for job in running if job['target']['pane'] not in prior)
        self.cli('wait-output', new['target']['pane'], '3', '--screen', 'recovery>')
        return new


class Reminders(LocalDesk):
    def setUp(self):
        super().setUp()
        self.anchor = self.cli('open', '--purpose', 'not stored', '--', '/bin/cat')
        self.layout = json.loads(self.cli('tabs'))['layout']
        self.owner = self.layout['instance']
        self.scope = ('allocate', self.owner['boot'], self.owner['keeper'],
                      self.layout['space'], self.layout['revision'])
        self.path = self.root / 'state/gentrix-desktop/reminders'

    def test_private_scope_is_checked_before_dispatch(self):
        boot, keeper, space, rev = self.scope[1:]
        for args in [('2' * 32, keeper, space, rev), (boot, '2' * 32, space, rev),
                     (boot, keeper, '2' * 32, rev), (boot, keeper, space, '0'),
                     (*self.scope[1:], self.anchor, 'right', '2')]:
            self.cli('allocate', *args, failure='Stale')
        self.assertFalse(self.path.exists())
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], self.layout)
        self.cli('send', self.anchor, data=b'secret-draft')
        launch = json.loads(self.cli(*self.scope, self.anchor, 'below', '1'))
        op = launch['operation']
        self.assertEqual(json.loads(self.cli('inspect', op))['opened'], launch['target'])
        self.cli('reminders', 'dismiss', op, boot, '2' * 32, failure='No matching reminder')
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)
        for value in [b'not stored', b'/bin/', b'secret-draft', bytes(self.root)]:
            self.assertNotIn(value, self.path.read_bytes())
        stop(self.node)
        self.assertEqual(json.loads(self.cli('reminders', 'count')), {'count': 1})
        saved, = json.loads(self.cli('reminders'))['reminders']
        tab, = self.layout['tabs']
        self.assertEqual(saved, dict(operation=op, instance=self.owner, space=space, layout=rev, project=None,
                                     placement=dict(tab=tab['id'], anchor=tab['root'], expected='1', side='below')))
        self.cli('reminders', 'dismiss', op, boot, keeper)
        self.assertEqual(json.loads(self.cli('reminders')), {'reminders': []})
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('inspect', op)), {'opened': launch['target']})
        self.assertEqual(len(json.loads(self.cli('list'))), 2)

    def test_private_failure_never_sends_an_untracked_request(self):
        for syscall in [b'fsync', b'rename']:
            failed = sp.run([BIN / 'gentrix', *self.scope], env=self.env, cwd=self.root, capture_output=True,
                            timeout=10, preexec_fn=lambda: no_space(syscall))
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn(b'Cannot save private reminder', failed.stderr)
            self.assertFalse(self.path.exists())
        self.path.symlink_to(self.root / 'unrelated')
        self.cli(*self.scope, failure='Cannot save private reminder')
        self.assertTrue(self.path.is_symlink())
        self.path.unlink()
        self.path.write_bytes(b'torn')
        self.path.chmod(0o600)
        self.cli('reminders', failure='damaged')
        self.cli('reminders', 'count', failure='damaged')
        self.cli(*self.scope, failure='damaged')
        self.assertEqual(self.path.read_bytes(), b'torn')
        self.path.unlink()
        self.path.parent.chmod(0o750)
        self.cli(*self.scope, failure='private directory')
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], self.layout)
        self.assertEqual(json.loads(self.cli('pending')), {'pending': []})

    def test_reviewed_space_keeps_creation_when_private_startup_fails(self):
        profile = self.root / '.config/gentrix/gentrix.toml'
        profile.parent.mkdir(parents=True)
        profile.write_text('schema=1\n[workspace]\nauto_start=true\n')
        token = json.loads(self.cli('space-plan'))['review']
        cmd = ('space-new', '--review', token, '--remember', 'Private space')
        result = sp.run([BIN / 'gentrix', *cmd], env=self.env, cwd=self.root, capture_output=True,
                        timeout=10, preexec_fn=lambda: no_space(b'rename'))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'created. Shell not started. Cannot save private reminder', result.stderr)
        self.assertNotIn(b'startup operation', result.stderr)
        self.assertFalse(self.path.exists())
        self.cli(*cmd, failure='Conflict')
        created, = json.loads(self.cli('spaces'))['spaces'][1:]
        self.assertEqual(created['name'], 'Private space')
        self.assertEqual(created['tabs'], [])
        self.assertEqual(len(json.loads(self.cli('list'))), 1)
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], [])
        stop(self.node)
        self.cli(*cmd[:-1], 'Offline', failure='cannot connect')
        self.node = self.service('gentrix-node')
        self.assertEqual(json.loads(self.cli('spaces'))['spaces'][1:], [created])

    def test_full_private_book_never_evicts_or_replays(self):
        self.path.parent.mkdir(mode=0o700)
        entries = [dict(operation=f'{n:032x}', instance=self.owner, space=self.layout['space'],
                        layout=self.layout['revision'], placement=None, project=None) for n in range(1, 129)]
        body = json.dumps(dict(v1=entries)).encode()
        self.path.write_bytes(hashlib.sha256(body).digest() + body)
        self.path.chmod(0o600)
        self.cli(*self.scope, failure='reminders full')
        self.assertEqual(json.loads(self.cli('reminders', 'count')), {'count': 128})
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'], entries)
        self.assertEqual(json.loads(self.cli('tabs'))['layout'], self.layout)
        self.cli('reminders', 'dismiss', entries[0]['operation'], *self.scope[1:3])
        launch = json.loads(self.cli(*self.scope))
        self.assertEqual(json.loads(self.cli('reminders'))['reminders'],
                         entries[1:] + [dict(entries[0], operation=launch['operation'])])
        self.assertEqual(len(json.loads(self.cli('list'))), 2)


class Storage(ReceiptDesk):
    def setUp(self):
        super().setUp()
        self.state = self.root / 'state/gentrix'
        self.layouts = self.state / 'layouts'
        self.catalog = self.state / 'catalog'

    def restart(self, cold=False):
        stop(self.node)
        if cold:
            stop(self.keeper)
            self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')

    def blocked(self, reason, *panes):
        self.assertEqual(json.loads(self.cli('storage')), {'storage': {'fault': reason}})
        desk = json.loads(self.cli('desk'))
        self.assertEqual(desk['storageFault'], reason)
        observer = json.loads(self.cli('tabs'))
        self.assertEqual(observer['storageFault'], reason)
        self.assertNotIn('interrupted', observer)
        self.assertEqual([t['root']['pane'] for t in desk['layout']['tabs']], list(panes))
        self.cli('open', '--', '/usr/bin/touch', 'unwanted', failure='StorageBlocked')
        self.cli('saved', failure='StorageBlocked')
        self.cli('journal', failure='StorageBlocked')
        self.cli('pending', failure='StorageBlocked')
        self.cli('inspect', OP, failure='StorageBlocked')
        self.assertFalse((self.root / 'unwanted').exists())
        self.assertCountEqual([j['target']['pane'] for j in json.loads(self.cli('list'))], panes)

    def test_journal_exhaustion_keeps_parked_jobs_and_receipts_reachable(self):
        from events import Events
        from layout import Layout
        first = self.cli('open', '--operation', OP, '--', '/bin/sh', '-i')
        other = self.cli('open', '--', '/bin/cat')
        original = self.status(first)
        self.cli('send', first, data=b'echo $$ pre')
        tab, end = json.loads(self.cli('tabs'))['layout']['tabs']
        for item in (tab, end):
            self.cli('park', item['id'], '1', 'unlimited')
        tab, end = json.loads(self.cli('parked'))['layout']['tabs']
        hold = tab['hold']['operation']
        rpc = Events.connect(self, ['journal.status', 'space.create'])
        before = rpc(journal={})['journal']
        # A legitimate rejected request still has a durable retry identity.
        # Use a single real client connection, without launching more jobs.
        for n in range(before['ordinaryRemaining']):
            conflict = dict(instance=original['target']['instance'], operation=f'{n+1:032x}', name='Home')
            self.assertEqual(rpc(create_space=conflict), {'refused': 'conflict'})
        full = json.loads(self.cli('journal'))['journal']
        self.assertEqual(full['ordinaryRemaining'], 0)
        self.assertGreater(full['recoverRemaining'], full['endRemaining'])
        self.assertEqual(rpc(create_space=conflict), {'refused': 'conflict'})
        self.cli('open', '--', '/usr/bin/touch', 'unwanted', failure='Exhausted')
        self.assertFalse((self.root / 'unwanted').exists())
        token = json.loads(self.cli('project-review', self.root))['review']
        self.cli('project-add', self.root, token, failure='Exhausted')
        self.cli('recover', tab['id'], '1', hold, failure='Stale')
        self.cli('recover', tab['id'], '2', OP, failure='Conflict')
        self.assertEqual(json.loads(self.cli('journal'))['journal'], full)
        self.assertEqual(json.loads(self.cli('inspect', OP))['opened'], original['target'])
        self.assertEqual(self.cli('open', '--operation', OP, '--', '/bin/sh', '-i'), first)
        self.cli('open', '--operation', OP, '--', '/bin/cat', failure='Conflict')
        fd, proc, _ = Layout.review(self, end, end['hold']['operation'])
        os.write(fd, f"end {end['id']}\n".encode())
        self.assertEqual(proc.wait(timeout=4), 0)
        self.cli('wait', other, '3')
        recover = ('recover', tab['id'], '2', '--operation', 'a' * 32, hold)
        result = self.cli(*recover)
        self.restart()
        self.assertEqual(self.cli(*recover), result)
        self.assertEqual(json.loads(self.cli('inspect', 'a' * 32)), json.loads(result))
        self.assertEqual(json.loads(self.cli('journal'))['journal']['recoverRemaining'],
                         full['recoverRemaining'] - 2)
        self.cli('park-review', tab['id'], '3', failure='Journal exhausted')
        self.cli('park', tab['id'], '3', failure='Exhausted')
        self.cli('send', first, data=b'served > record; exit 17\n')
        self.assertEqual(json.loads(self.cli('wait', first, '3'))['exit'], 17)
        self.assertEqual((self.root / 'record').read_text(), f"{original['pid']} preserved\n")

    def test_missing_live_state_does_not_seed_a_second_catalog(self):
        pane = self.cli('open', '--operation', OP, '--', '/bin/sh', '-i')
        original = self.status(pane)
        self.cli('send', pane, data=b'echo $$ par')
        stop(self.node)
        backup = self.state.rename(self.root / 'held')
        self.restart()
        self.blocked('damaged', pane)
        self.assertFalse(self.state.exists())
        tab, = json.loads(self.cli('tabs'))['layout']['tabs']
        self.cli('park', tab['id'], tab['revision'], failure='StorageBlocked')
        observer, _ = self.attach(pane, '--read-only')
        until(observer, b'echo $$ par')
        self.cli('resize', pane, '109', '29')
        self.cli('send', pane, data=b'tial >> record; stty size\n')
        until(observer, b'29 109')
        self.assertEqual((self.root / 'record').read_text(), f"{original['pid']} partial\n")
        backup.rename(self.state)
        self.assertEqual(json.loads(self.cli('storage'))['storage']['fault'], 'damaged')
        self.restart()
        self.assertEqual(json.loads(self.cli('inspect', OP))['opened'], original['target'])
        self.assertEqual(self.status(pane)['pid'], original['pid'])
        self.cli('open', '--', '/bin/true')

    def test_exclusive_writer_and_unsafe_permissions(self):
        pane = self.cli('open', '--', '/bin/cat')
        stop(self.node)
        fd = os.open(self.catalog, os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.restart()
            self.blocked('locked', pane)
        finally:
            os.close(fd)
        self.restart()
        self.layouts.chmod(0o750)
        self.cli('open', '--', '/bin/true', failure='StorageBlocked')
        self.blocked('access', pane)
        self.assertEqual(self.layouts.stat().st_mode & 0o777, 0o750)
        self.cli('send', pane, data=b'still-live\n')
        watcher, _ = self.attach(pane, '--read-only')
        until(watcher, b'still-live\r\nstill-live')

    def test_replaced_directory_while_node_is_live(self):
        pane = self.cli('open', '--', '/bin/cat')
        self.layouts.rename(self.root / 'displaced')
        self.layouts.mkdir(mode=0o700)
        self.cli('open', '--', '/bin/true', failure='StorageBlocked')
        self.blocked('damaged', pane)
        self.assertFalse(list(self.layouts.iterdir()))

    def test_rolled_back_catalog_and_checkpoints_with_live_witness(self):
        first = self.cli('open', '--operation', OP, '--', '/bin/cat')
        stop(self.node)
        older = shutil.copytree(self.state, self.root / 'older')
        self.restart()
        second = self.cli('open', '--', '/bin/cat')
        stop(self.node)
        self.state.rename(self.root / 'newer')
        older.rename(self.state)
        self.restart()
        self.blocked('damaged', first, second)
        # Without the independent witness the earlier generation is evidence
        # only. Neither launch is replayed, nor is the old receipt a live job.
        self.restart(cold=True)
        desk = json.loads(self.cli('desk'))
        self.assertEqual(desk['layout']['tabs'], [])
        old, = desk['interrupted']['layout']['tabs']
        self.assertEqual(old['root']['pane'], first)
        self.cli('inspect', OP, failure='Stale')
        self.assertEqual(json.loads(self.cli('list')), [])

    def test_torn_generation_then_no_good_generation(self):
        first = self.cli('open', '--', '/bin/cat')
        self.cli('open', '--', '/bin/cat')
        stop(self.node)
        (self.layouts / 'v1-2.seal').write_bytes(b'torn')
        self.restart(cold=True)
        prior = json.loads(self.cli('desk'))['interrupted']
        self.assertTrue(prior['fallback'])
        tab, = prior['layout']['tabs']
        self.assertEqual(tab['root']['pane'], first)
        stop(self.node)
        (self.layouts / 'v1-1.seal').write_bytes(b'torn')
        self.restart()
        self.blocked('damaged')
        self.assertEqual((self.layouts / 'v1-2.seal').read_bytes(), b'torn')

    def test_missing_or_newer_half_on_cold_start(self):
        self.cli('open', '--', '/bin/cat')
        stop(self.node)
        backup = self.catalog.rename(self.root / 'catalog')
        self.restart(cold=True)
        self.blocked('damaged')
        self.assertFalse(self.catalog.exists())
        stop(self.node)
        backup.rename(self.catalog)
        (self.catalog / 'format').write_text('gentrix-catalog-v99\n')
        self.restart()
        self.blocked('damaged')
        self.assertEqual((self.catalog / 'format').read_text(), 'gentrix-catalog-v99\n')

    def test_no_space_on_first_open(self):
        stop(self.node)
        self.state.rename(self.root / 'held')
        self.restricted_node(b'mkdir', b'mkdirat')
        self.blocked('full')
        self.assertFalse(self.state.exists())

    def test_inspect_repairs_receipt_only_on_the_original_keeper(self):
        first = self.cli('open', '--', '/bin/cat')
        self.assertEqual(json.loads(self.cli('pending')), {'pending': []})
        child = self.unreceipted(OP)
        target = child['target']
        pane = target['pane']
        self.cli('send', pane, data=b'echo pre')
        self.restart()
        initial = json.loads(self.cli('saved'))
        expected = {'pending': [dict(operation=OP, instance=target['instance'], sameKeeper=True)]}
        boot, keeper = target['instance']['boot'], target['instance']['keeper']
        for args in [('pending',), ('inspect', OP)]:
            self.cli(*args, '--instance', '2' * 32, keeper, failure='Stale')
            self.cli(*args, '--instance', boot, '2' * 32, failure='Stale')
            self.cli(*args, '--instance', 'bad', keeper, failure='invalid BootId')
            self.cli(*args, '--instance', boot, '0' * 32, failure='invalid KeeperId')
        for _ in range(2):
            self.assertEqual(json.loads(self.cli('pending')), expected)
        self.assertEqual(json.loads(self.cli('saved')), initial)
        self.assertEqual(json.loads(self.cli('inspect', OP)), {'opened': target})
        self.assertEqual(json.loads(self.cli('pending')), {'pending': []})
        self.restart()
        self.assertEqual(json.loads(self.cli('pending')), {'pending': []})
        self.assertEqual(json.loads(self.cli('inspect', OP)), {'opened': target})
        self.assertEqual(self.status(pane)['pid'], child['pid'])
        self.assertCountEqual([j['target']['pane'] for j in json.loads(self.cli('list'))], [first, pane])
        self.cli('send', pane, data=b'served >> proof; exit 17\n')
        self.assertEqual(json.loads(self.cli('wait', pane, '3'))['exit'], 17)
        self.assertEqual((self.root / 'proof').read_text(), 'preserved\n')
        self.assertEqual((self.root / 'launches').read_text(), f"{child['pid']}\n")

    def test_cold_unreceipted_launch_is_not_a_retry_ticket(self):
        self.cli('open', '--', '/bin/true')
        child = self.unreceipted(OP)
        self.restart(cold=True)
        expected = {'pending': [dict(operation=OP, instance=child['target']['instance'], sameKeeper=False)]}
        self.assertEqual(json.loads(self.cli('pending')), expected)
        self.assertEqual(json.loads(self.cli('desk'))['layout']['tabs'], [])
        self.cli('inspect', OP, failure='Stale')
        self.cli('open', '--operation', OP, '--', '/usr/bin/touch', 'unwanted', failure='Conflict')
        self.assertEqual(json.loads(self.cli('pending')), expected)
        self.assertEqual(json.loads(self.cli('list')), [])
        self.assertEqual((self.root / 'launches').read_text(), f"{child['pid']}\n")
        self.assertFalse((self.root / 'unwanted').exists())

    def test_pending_order_is_reservation_order_not_operation_sort(self):
        self.cli('open', '--', '/bin/cat')
        first = self.unreceipted('f' * 32)
        self.restart()
        other = self.unreceipted('1' * 32)
        self.restart()
        pending = json.loads(self.cli('pending'))['pending']
        self.assertEqual([row['operation'] for row in pending], ['f' * 32, '1' * 32])
        self.assertEqual(json.loads(self.cli('inspect', '1' * 32)), {'opened': other['target']})
        self.assertEqual(json.loads(self.cli('pending'))['pending'], pending[:1])
        self.assertEqual(json.loads(self.cli('inspect', 'f' * 32)), {'opened': first['target']})
        self.assertEqual(json.loads(self.cli('pending'))['pending'], [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
