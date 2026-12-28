"""Never infer an effect from an interrupted response or from an older image."""
import subprocess as sp
from appliance import appliance
from controller import Controller


def cuts(root):
    with appliance(root, 'cuts') as vm:
        c = Controller(root, vm)
        key = c.keys[0]
        c.append(key, 'Acknowledged prefix')
        trials = []
        for phase in ('staged', 'commit', 'fence', 'ack'):
            prefix = c.rows
            cmd = c.command(key, c.grant(key), 'Boundary: ' + phase)
            reply = c.send(key, cmd, phase)
            if phase == 'ack':
                c.record(cmd, reply)
                vm.stop()
            else:
                assert reply == {'result': 'interrupted'}
            gate = c.start(('ready', 'ahead'))
            rows = c.audit(prefix, [(cmd, reply.get('doc'))], uncertain=True)
            added = len(rows) - len(prefix)
            if phase != 'commit':
                assert added == int(phase in ('fence', 'ack'))
            assert (gate == 'ahead') == (added == 1 and phase != 'ack')
            if gate == 'ahead':
                c.blocked(key, cmd)
                # Operator comparison with the pending command above succeeded.
                # Only now publish the new checkpoint and restart.
                c.observe(rows)
                vm.stop()
                c.start()
            receipt = c.lookup(key, cmd)
            if added:
                assert receipt['result'] == 'saved' and receipt['doc'] == rows[-1]['_docID']
            else:
                assert receipt == {'result': 'unknown'}
                assert c.send(key, cmd | dict(session=c.session)) == {'result': 'denied'}
            c.audit(rows)
            trials.append(dict(phase=phase, gate=gate, before=len(prefix), cold=len(rows),
                               result=receipt['result']))
        return dict(trials=trials, boot_ms=vm.boots)


def rollback(root):
    with appliance(root, 'rollback') as vm:
        c = Controller(root, vm)
        key = c.keys[0]
        c.append(key, 'Common prefix')
        prefix = c.rows
        vm.stop()
        backup = root / 'backup.raw'
        current = vm.disk
        sp.run(['cp', '--sparse=always', current, backup], check=True)
        c.start()
        saved = c.append(key, 'Current branch')
        head = c.rows
        vm.stop()
        vm.disk = backup
        old = c.start('behind')
        c.blocked(key, saved)
        c.audit(prefix)
        vm.stop()
        # Negative control: the independent witness has itself been rolled back.
        c.observe(prefix)
        undetected = c.start()
        c.append(key, 'Another branch')
        forked = c.rows
        vm.stop()
        c.observe(head)
        fork = c.start('fork')
        c.blocked(key, saved)
        c.audit(forked)
        vm.stop()
        vm.disk = current
        c.path.unlink()
        missing = c.start('missing')
        c.blocked(key, saved)
        c.audit(head)
        vm.stop()
        c.observe(head)
        restored = c.start()
        assert c.lookup(key, saved)['doc'] == head[-1]['_docID']
        c.audit(head)
        return dict(prefix=len(prefix), current=len(head), old=old, both_old=undetected,
                    divergent=fork, missing=missing, restored=restored, boot_ms=vm.boots)


def pressure(root):
    with appliance(root, 'pressure') as vm:
        c = Controller(root, vm)
        key = c.keys[0]
        c.append(key, 'Before pressure')
        cmd = c.command(key, c.grant(key), 'x' * 640)
        stats = vm.ask('fill')
        assert stats['errno'] == 28 and stats['after'] == 0
        preflight = c.send(key, cmd)
        assert preflight == {'result': 'pressure'}
        assert vm.ask('release')['free'] >= c.limits['reserve']
        c.audit(c.rows)
        error = c.send(key, cmd, 'fill')
        assert error['volume']['errno'] == 28 and error['volume']['after'] == 0
        assert error['result'] == 'unknown' and error['native_enospc'], error['result']
        c.blocked(key, cmd)
        vm.stop()
        # Guest removes only its own pressure file, before opening the native store.
        c.start()
        cold = c.audit(c.rows)
        assert c.lookup(key, cmd) == {'result': 'unknown'}
        fresh = c.append(key, 'Explicit new command after recovery')
        vm.stop()
        c.start()
        assert c.lookup(key, fresh)['doc'] == c.rows[-1]['_docID']
        c.audit(c.rows)
        return dict(preflight=preflight['result'], first_fill=stats, raced=error,
                    cold_rows=len(cold), recovered_rows=len(c.rows), boot_ms=vm.boots)
