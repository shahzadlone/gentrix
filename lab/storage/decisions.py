"""One owner and one pending request. A separate synced append witnesses dispatch, not catalog replay."""

import os
import signal
from concurrent.futures import Future, ThreadPoolExecutor
from queue import Queue
from threading import Barrier

from stores import catalogs, transaction

PENDING = (0, 0, 0, 0, 1, 0)
APPROVE = (41, 1, 1, 1, 0)  # operation, actor, answer, installation generation, expected revision
DENY = (42, 2, 2, 1, 0)
OUTCOMES = ["pending", "recorded", "unknown", "acknowledged"]
CUTS = {
    "before intent commit": (0, 0),
    "after intent commit": (1, 0),
    "before dispatch": (2, 0),
    "after dispatch": (2, 1),
    "before acknowledgement commit": (2, 1),
    "after acknowledgement commit": (3, 1),
}


def prepare(db):
    db.init()
    assert catalogs.apply(db, 1, 0, 65) == "applied"
    assert snapshot(db) == (("Work", 1, 1), PENDING)


def snapshot(db):
    with transaction(db):
        return db.state()


def boundary(cut, point):
    if cut == point:
        os.kill(os.getpid(), signal.SIGKILL)


def intent(db, action, cut=None):
    op, actor, answer, generation, base = action
    with transaction(db):
        space, row = db.state()
        revision, recorded, by, choice, origin, stage = row
        if generation != space[1]:
            return "retired"
        if stage and recorded == op:
            return (
                OUTCOMES[stage]
                if (actor, answer, generation, base) == (by, choice, origin, revision - 1)
                else "conflict"
            )
        if revision != base or stage:
            return "stale"
        db.decide((revision + 1, op, actor, answer, generation, 1))
        boundary(cut, "before intent commit")
    boundary(cut, "after intent commit")
    return "accepted"


def dispatch(db, witness, cut=None):
    with transaction(db):
        space, row = db.state()
        assert space[1] == row[4] and row == (1, *APPROVE[:4], 1)
        db.decide((*row[:-1], 2))
    boundary(cut, "before dispatch")
    with witness.open("ab", buffering=0) as f:
        assert f.write(b"41\n") == 3
        os.fsync(f.fileno())
    boundary(cut, "after dispatch")
    with transaction(db):
        _, row = db.state()
        assert row == (1, *APPROVE[:4], 2)
        db.decide((*row[:-1], 3))
        boundary(cut, "before acknowledgement commit")
    boundary(cut, "after acknowledgement commit")


def recover(db, cut, witness):
    stage, count = CUTS[cut]
    expected = (1, *APPROVE[:4], stage) if stage else PENDING
    assert snapshot(db) == (("Work", 1, 1), expected)
    catalogs.verify(db, (1, 65), [(1, 0, 65)])
    if stage:
        assert intent(db, APPROVE) == OUTCOMES[stage]
        assert intent(db, DENY) == "stale"
        assert snapshot(db)[1] == expected
    else:
        assert intent(db, APPROVE) == "accepted"
        assert intent(db, APPROVE) == "recorded"
    assert witness.read_bytes() == b"41\n" * count
    return OUTCOMES[stage], count


def race(db):
    mailbox = Queue()
    both_read = Barrier(2, timeout=5)

    def client(action):
        def rpc(fn, *args):
            reply = Future()
            mailbox.put((fn, args, reply))
            return reply.result(timeout=5)

        assert rpc(snapshot)[1] == PENDING
        both_read.wait()
        return rpc(intent, action)

    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(client, action) for action in (APPROVE, DENY)]
        for _ in range(4):
            fn, args, reply = mailbox.get(timeout=5)
            reply.set_result(fn(db, *args))
        outcomes = [request.result() for request in requests]
    assert sorted(outcomes) == ["accepted", "stale"]
    winner = (APPROVE, DENY)[outcomes.index("accepted")]
    assert intent(db, winner) == "recorded"
    for field in (1, 2, 4):
        changed = list(winner)
        changed[field] += 1
        assert intent(db, changed) == "conflict"
    assert snapshot(db)[1] == (1, *winner[:4], 1)
    return outcomes


def revoke(db):
    # A view already in flight must be reauthorized before publication, even with a valid snapshot.
    def refresh(read, cache):
        if snapshot(db)[0][2]:
            cache["layout"] = read()
        else:
            cache.clear()

    cache = {}
    with db.reader() as read:
        refresh(read, cache)
        assert cache == {"layout": 1}
        with transaction(db):
            db.state()
            db.permissions(1)
        assert read() == 1
        refresh(read, cache)
        assert not cache
