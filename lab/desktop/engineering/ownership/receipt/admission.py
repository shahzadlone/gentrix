"""Client races use a single Rust owner, not a distributed lock."""
from collections import Counter
import subprocess as sp

from appliance import appliance
from controller import Controller


def race(c, case):
    a, b = c.keys[:2]
    grant = c.grant(a)
    cmd = c.command(a, grant, '峰 · café\nexact bytes')
    items = [(a, cmd)] * 8
    if case == 'changed':
        items[4:] = [(a, cmd | dict(body='峰 · café\nexact bytes'))] * 4
    elif case == 'distinct':
        items[1:] = [(a, c.command(a, grant)) for _ in range(7)]
    elif case == 'devices':
        items[1:] = [(b, c.command(b, c.grant(b)))]
    envelopes = [k.sign(m) for k, m in items]
    replies = c.vm.ask('race', items=envelopes)['outcomes']
    counts = Counter(r['result'] for r in replies)
    expected = dict(same=dict(duplicate=7), changed=dict(duplicate=3, conflict=4),
                    distinct=dict(stale=7), devices=dict(stale=1))
    assert counts == dict(inserted=1, **expected[case]), counts
    index = next(i for i, r in enumerate(replies) if r['result'] == 'inserted')
    key, winner = items[index]
    reply = replies[index]
    for r in replies:
        if r['result'] == 'duplicate':
            assert (r['doc'], r['revision']) == (reply['doc'], reply['revision'])
    c.record(winner, reply)
    assert c.lookup(key, winner)['doc'] == reply['doc']
    return dict(case=case, counts=counts, revision=reply['revision'], winner=index), winner


def authority(c, first):
    phone, tablet, spare, replacement = c.keys
    outcomes = {}
    def check(name, result, expected='denied'):
        assert result == {'result': expected}, name
        outcomes[name] = result['result']

    expired = c.command(phone, c.grant(phone, ms=0))
    check('expired', c.send(phone, expired))
    withdrawn = c.command(phone, c.grant(phone))
    c.vm.ask('withdraw', actor=phone.actor)
    check('withdrawn', c.send(phone, withdrawn))
    valid = c.command(phone, c.grant(phone))
    check('other_target', c.send(phone, valid | dict(target='other')))
    check('other_key', c.send(tablet, valid))
    check('wrong_proof', c.send(phone, valid | dict(proof=withdrawn['proof'])))
    check('blank', c.send(phone, valid | dict(body=' ')))
    check('too_large', c.send(phone, valid | dict(body='界' * 214)))
    check('other_reader', c.lookup(tablet, first), 'unknown')
    check('different_base', c.send(phone, first | dict(base=valid['base'])), 'conflict')
    stolen = c.command(tablet, c.grant(tablet), reference=first['reference'])
    check('other_owner', c.send(tablet, stolen))
    c.record(valid, c.send(phone, valid))

    saved = c.append(tablet, 'Owned before revocation')
    pending = c.command(tablet, c.grant(tablet))
    c.vm.ask('revoke', actor=tablet.actor)
    c.allowed.remove(tablet)
    check('revoked_pending', c.send(tablet, pending))
    check('revoked_repeat', c.send(tablet, saved))
    check('revoked_read', c.lookup(tablet, saved))
    check('revoked_offer', c.grant(tablet))

    lost = c.append(spare, 'Owned before key loss')
    lookup = c.command(spare, verb='lookup', reference=lost['reference'])
    spare.path.unlink()
    try:
        spare.sign(lookup)
    except sp.CalledProcessError as error:
        outcomes['sign_without_key_exit'] = error.returncode
    else:
        raise AssertionError('signature after client key loss')
    check('replacement_as_owner', c.send(replacement, lookup))
    check('replacement_read', c.lookup(replacement, lost), 'unknown')
    live = c.command(phone, c.grant(phone))
    old_envelope = phone.sign(live)
    c.vm.stop()
    c.start()
    check('old_session', c.vm.ask('submit', item=old_envelope))
    check('resigned_old_grant', c.send(phone, live | dict(session=c.session)))
    check('revoked_after_boot', c.lookup(tablet, saved))
    check('replacement_after_boot', c.lookup(replacement, lost), 'unknown')
    c.audit(c.rows)
    return outcomes


def admission(root):
    with appliance(root, 'admission') as vm:
        c = Controller(root, vm)
        key = c.keys[0]
        races = []
        for _ in range(3):
            for case in ('same', 'changed', 'distinct', 'devices'):
                row, winner = race(c, case)
                if not races:
                    first = winner
                races.append(row)
        checks = authority(c, first)
        limit = c.limits['capacity']
        # One batch witness, not a per-write checkpoint. Verify every new row
        # against the accepted command and document ID before advancing it.
        tail = []
        for seq in range(len(c.rows) + 1, limit + 1):
            cmd = c.command(key, c.grant(key), f'{seq:03}' + 'x' * 637)
            r = c.send(key, cmd)
            assert r['result'] == 'inserted' and r['revision'] == seq
            tail.append((cmd, r['doc']))
        c.observe(c.audit(c.rows, tail))
        blocked = c.send(key, c.command(key, c.grant(key)))
        assert blocked == {'result': 'capacity'}
        vm.stop()
        c.start()
        cold = c.audit(c.rows)
        assert c.send(key, c.command(key, c.grant(key))) == blocked
        repeat = first | dict(session=c.session)
        retry = c.send(key, repeat)
        assert retry == {'result': 'check_only'}
        conflict = c.send(key, repeat | dict(body='changed'))
        assert conflict == {'result': 'conflict'}
        receipt = c.lookup(key, first)
        assert receipt['doc'] == cold[0]['_docID'] and receipt['revision'] == 1
        assert receipt['age_ms'] >= c.limits['retry_ms']
        assert c.lookup(key, tail[-1][0])['doc'] == cold[-1]['_docID']
        assert c.audit(cold) == cold
        retention = dict(cold_rows=len(cold), oldest_ms=receipt['age_ms'], oldest=receipt['revision'],
                         newest=cold[-1]['revision'], repeat=retry['result'], changed=conflict['result'],
                         overflow=blocked['result'])
        return dict(races=races, authority=checks, retention=retention, limits=c.limits, boot_ms=vm.boots)
