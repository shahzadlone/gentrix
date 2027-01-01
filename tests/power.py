"""Sleep inhibition through a private Linux bus. Never request a host inhibitor."""
import ctypes
import json
import os
from pathlib import Path
import select
import signal
import socket
import subprocess as sp
import sys
import unittest

from runtime import BIN, LocalDesk, stop


ACTIVE = 'Keep awake while the selected task is running'
CONTINUOUS = 'Keep awake continuously'


def issuer(address, channel, automatic):
    # Exercise the actual sd-bus exchange, including FD ownership. The test
    # controls logind's side of each pipe and can interrupt a pending call.
    import dbus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib

    DBusGMainLoop(set_as_default=True)
    conn = dbus.bus.BusConnection(address)
    name = dbus.service.BusName('org.freedesktop.login1', bus=conn, do_not_queue=True)

    class Manager(dbus.service.Object):
        @dbus.service.method('org.freedesktop.login1.Manager', in_signature='ssss', out_signature='h')
        def Inhibit(self, what, who, why, how):
            read, write = os.pipe2(os.O_CLOEXEC | os.O_NONBLOCK)
            try:
                socket.send_fds(channel, [json.dumps([what, who, why, how]).encode()], [read])
                reply = b'grant' if automatic else channel.recv(32)
                if reply == b'deny':
                    raise dbus.exceptions.DBusException('Not permitted', name='org.freedesktop.DBus.Error.AccessDenied')
                if reply == b'invalid':
                    return dbus.types.UnixFd(read)
                if reply != b'grant':
                    raise RuntimeError('unknown test action')
                return dbus.types.UnixFd(write)
            finally:
                os.close(read)
                os.close(write)

    service = Manager(name, '/org/freedesktop/login1')
    channel.send(b'ready')
    GLib.MainLoop().run()
    service.remove_from_connection()


class Power(LocalDesk):
    def test_observation_and_revision_guards_never_request_an_inhibitor(self):
        from events import Events
        report = json.loads(self.cli('power'))
        instance = report['instance']
        guard = ('--instance', instance['boot'], instance['keeper'])
        self.assertEqual(report['power'], dict(revision='0', mode='never', reason='default'))
        client = Events.connect(self, ['host.power'])
        self.assertEqual(client(power=dict(instance=instance)), {'power': report})
        self.assertEqual(client(power=dict(instance=instance, change=dict(expected='0', mode='never'))),
                         {'refused': 'denied'})
        self.assertEqual(json.loads(self.cli('power', 'never', '0', *guard)), report)
        example = json.loads(self.cli('describe', '--examples', *guard))['examples']['host.power']['request']
        self.assertEqual(json.loads(self.cli('observe', data=json.dumps(example).encode())), report)
        self.cli('observe', data=json.dumps(dict(example, mode='never')).encode(), failure='Invalid')
        self.cli('power', 'never', '0', failure='Gentrix · local runtime')
        self.cli('power', 'never', '00', *guard, failure='Gentrix · local runtime')
        self.cli('power', 'never', '1', *guard, failure='Conflict')
        self.cli('power', 'never', '0', *guard[:-1], '1' * 32, failure='Stale')
        self.assertEqual(json.loads(self.cli('power')), report)

    def private_bus(self, automatic=False):
        if not self.private_mount_child(__file__):
            return False
        stop(self.node)
        stop(self.keeper)
        path = self.root / 'private-bus'
        bus = sp.Popen(['dbus-daemon', '--session', '--nofork', '--print-address=1', '--address=unix:path=' + str(path)],
                       env=self.env, cwd=self.root, stdin=sp.DEVNULL, stdout=sp.PIPE)
        self.addCleanup(stop, bus)
        address = bus.stdout.readline().decode().strip()
        self.assertTrue(address.startswith('unix:path=' + str(path)))
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.mount(os.fsencode(path), b'/run/dbus/system_bus_socket', None, 4096, None):
            raise OSError(ctypes.get_errno(), 'private bus bind mount')
        self.assertTrue(os.path.samefile(path, '/run/dbus/system_bus_socket'))
        self.env['DBUS_SYSTEM_BUS_ADDRESS'] = 'unix:path=/not-the-system-bus'
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        self.owner = json.loads(self.cli('power'))['instance']
        self.guard = ('--instance', self.owner['boot'], self.owner['keeper'])
        if not automatic:
            self.cli('power', 'continuous', '0', *self.guard, failure='Unsupported')
        self.channel, other = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.addCleanup(self.channel.close)
        self.channel.settimeout(4)
        with other:
            proc = sp.Popen([sys.executable, '-B', Path(__file__).resolve(), '--issuer', address,
                             str(other.fileno()), str(int(automatic))], cwd=self.root, env=self.env,
                            stdin=sp.DEVNULL, pass_fds=[other.fileno()])
            self.addCleanup(stop, proc)
        self.assertEqual(self.channel.recv(32), b'ready')
        return True

    def lease(self, reason):
        msg, fds, _, _ = socket.recv_fds(self.channel, 1024, 1, socket.MSG_CMSG_CLOEXEC)
        fd, = fds
        self.addCleanup(os.close, fd)
        self.assertEqual(json.loads(msg), ['sleep', 'Gentrix', reason, 'block'])
        return fd

    def pending(self, mode, revision, target=None):
        args = ['--target', json.dumps(target)] if target else []
        child = sp.Popen([BIN / 'gentrix', 'power', mode, str(revision), *args, *self.guard],
                         env=self.env, cwd=self.root, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.PIPE)
        self.addCleanup(child.stderr.close)
        self.addCleanup(stop, child)
        return child, self.lease(ACTIVE if target else CONTINUOUS)

    def answer(self, proc, response='grant', refused=None):
        self.channel.send(response.encode())
        out, err = proc.communicate(timeout=4)
        self.assertEqual(proc.returncode, int(bool(refused)), (out, err))
        if refused:
            self.assertEqual(json.loads(out), {'refused': refused})
        else:
            self.assertEqual(json.loads(out), json.loads(self.cli('power')))

    def released(self, fd):
        # No read-side API calls until HUP: the keeper must release even
        # without any clients or a node driving it. Detect leaked duplicates.
        self.assertEqual(select.select([fd], [], [], 3)[0], [fd])
        self.assertEqual(os.read(fd, 1), b'')

    def state(self, rev, mode='never', reason='selected'):
        expected = dict(revision=str(rev), mode=mode, reason=reason)
        self.assertEqual(json.loads(self.cli('power', *self.guard)), dict(instance=self.owner, power=expected))

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_PRIVATE_MOUNTS') == '1', 'needs private mounts and dbus-python')
    def test_real_descriptors_expire_without_viewers_and_never_retarget(self):
        if not self.private_bus():
            return
        pane = self.cli('open', '--', '/bin/cat')
        target = self.status(pane)['target']
        self.cli('power', 'active', '0', '--target', json.dumps(dict(target, occupant='2')), *self.guard, failure='Stale')
        self.cli('power', 'active', '0', '--target', json.dumps(target), failure='Gentrix · local runtime')
        proc, fd = self.pending('active', 0, target)
        self.cli('power', 'continuous', '0', *self.guard, failure='Busy')
        self.cli('send', pane, data=b'while waiting\n')
        self.cli('wait-output', pane, '1', '--screen', 'while waiting')
        self.answer(proc)
        self.state(1, {'active': target})
        self.cli('power', 'active', '1', '--target', json.dumps(target), *self.guard)
        self.cli('power', 'never', '0', *self.guard, failure='Conflict')
        for reply, reason in [('deny', 'denied'), ('invalid', 'unsupported')]:
            proc, rejected = self.pending('continuous', 1)
            self.answer(proc, reply, reason)
            self.released(rejected)
            self.state(1, {'active': target})
        other = self.cli('open', '--', '/bin/cat')
        location = json.loads(self.cli('address', pane))
        self.cli('park', location['tab'], location['tabRevision'], 'unlimited')
        stop(self.node)
        self.node = self.service('gentrix-node')
        self.state(1, {'active': target})
        self.assertFalse(select.select([fd], [], [], 0)[0])
        leader = os.pidfd_open(self.status(pane)['pid'])
        self.addCleanup(os.close, leader)
        stop(self.node)
        signal.pidfd_send_signal(leader, signal.SIGTERM)
        self.released(fd)
        self.node = self.service('gentrix-node')
        self.state(2, reason='task_unavailable')
        self.cli('power', 'active', '2', '--target', json.dumps(target), *self.guard, failure='Stale')
        survivor = self.status(other)['target']
        proc, late = self.pending('active', 2, survivor)
        self.cli('send', other, data=b'\x04')
        self.cli('wait', other, '1')
        self.answer(proc, refused='stale')
        self.released(late)
        self.state(2, reason='task_unavailable')
        proc, continuous = self.pending('continuous', 2)
        self.answer(proc)
        self.state(3, 'continuous')
        # Even a new child must never inherit the keeper's sleep descriptor.
        self.cli('open', '--', '/bin/cat')
        self.cli('power', 'never', '3', *self.guard)
        self.released(continuous)
        self.state(4)
        proc, until_exit = self.pending('continuous', 4)
        self.answer(proc)
        stop(self.node)
        stop(self.keeper)
        self.released(until_exit)
        self.keeper = self.service('gentrix-keeper')
        self.node = self.service('gentrix-node')
        self.cli('power', 'never', '5', *self.guard, failure='Stale')
        self.assertEqual(json.loads(self.cli('power'))['power'], dict(revision='0', mode='never', reason='default'))

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_PRIVATE_MOUNTS') == '1', 'needs private mounts and dbus-python')
    def test_lost_inhibitor_revokes_even_a_pending_replacement(self):
        if not self.private_bus():
            return
        pane = self.cli('open', '--', '/bin/cat')
        proc, fd = self.pending('continuous', 0)
        self.answer(proc)
        proc, pending = self.pending('active', 1, self.status(pane)['target'])
        # Replace the only read end, preserving the descriptor number for cleanup.
        with open(os.devnull, 'rb') as null:
            os.dup2(null.fileno(), fd)
        self.state(2, reason='inhibitor_lost')
        self.answer(proc, refused='conflict')
        self.released(pending)
        self.state(2, reason='inhibitor_lost')
        self.assertFalse(select.select([self.channel], [], [], 0)[0])

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_PRIVATE_MOUNTS') == '1', 'needs private mounts and dbus-python')
    def test_timeout_never_adopts_a_late_inhibitor(self):
        if not self.private_bus():
            return
        proc, late = self.pending('continuous', 0)
        out, err = proc.communicate(timeout=5)
        self.assertEqual((proc.returncode, json.loads(out)), (1, {'refused': 'offline'}), err)
        self.channel.send(b'grant')
        self.released(late)
        self.state(0, reason='default')
        self.assertFalse(select.select([self.channel], [], [], 0)[0])

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_PRIVATE_MOUNTS') == os.environ.get('GENTRIX_TEST_SYSTEMD') == '1',
                         'needs private mounts, dbus-python and a user manager')
    def test_managed_owner_loss_releases_without_calling_it_an_exit(self):
        from managed import Managed
        manager = self.root / 'systemd'
        manager.mkdir(mode=0o700)
        (manager / 'private').symlink_to(Path(os.environ['XDG_RUNTIME_DIR']) / 'systemd/private')
        self.env['DBUS_SESSION_BUS_ADDRESS'] = os.environ['DBUS_SESSION_BUS_ADDRESS']
        if not self.private_bus():
            return
        pane = Managed.launch(self, '--', '/bin/cat')
        target = self.status(pane)['target']
        owner = json.loads(self.cli('memory', pane))['managed']['ownerPid']
        proc, fd = self.pending('active', 0, target)
        self.answer(proc)
        self.state(1, {'active': target})
        Managed.kill_unit(self, 'owner', target, [owner])
        self.released(fd)
        self.state(2, reason='task_unavailable')
        self.assertEqual(json.loads(self.cli('list'))['partial_inventory']['unavailable'], [target])

    @unittest.skipUnless(os.environ.get('GENTRIX_TEST_PRIVATE_MOUNTS') == '1' and os.environ.get('GENTRIX_QT_CAPTURE'),
                         'needs native Qt, private mounts and dbus-python')
    def test_settings_review_shares_one_inhibitor_with_an_observer(self):
        if not self.private_bus(automatic=True):
            return
        pane = self.cli('open', '--', '/bin/cat')
        original = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='offscreen', GENTRIX_QT_CAPTURE=str(Path(os.environ['GENTRIX_QT_CAPTURE']).resolve()))
        sp.run([BIN / 'gentrix-qt-test', '--power', pane], cwd=self.root, env=env, timeout=24, check=True)
        self.released(self.lease(ACTIVE))
        self.released(self.lease(CONTINUOUS))
        self.assertFalse(select.select([self.channel], [], [], 0)[0])
        self.state(3)
        self.assertEqual(self.status(pane)['target'], original['target'])
        self.assertEqual(self.status(pane)['pid'], original['pid'])


if __name__ == '__main__':
    if sys.argv[1:2] == ['--issuer']:
        issuer(sys.argv[2], socket.socket(fileno=int(sys.argv[3])), bool(int(sys.argv[4])))
    else:
        unittest.main()
