"""Runs only inside the two disposable Gentrix lab VMs. Control never carries database rows."""

import json
import socket
import sys
from contextlib import closing
from pathlib import Path
from time import monotonic, sleep

from peers import CLIENTS, NativePeer, edits, fetch, offline, publish, render
from workspace import active, digest, open_db, transaction

KIT = Path("/kit")


def confirm(db, expected, native):
    until = monotonic() + 6
    while True:
        with db.reading():
            current = sorted(db.rows("Intent"))
            scalars = sorted(db.rows("Scalar")) if native else []
        if current == expected:
            break
        if monotonic() >= until:
            raise AssertionError((len(current), len(expected)))
        sleep(0.02)
    if native:
        assert len(scalars) == len(CLIENTS) and all(
            split in (30, 70) for _, split in scalars
        )
    heads = render(current)
    if len(current) >= 60:
        assert len(heads) == 3 * len(CLIENTS)
        for i, name in enumerate(CLIENTS):
            tab = 2 * active(name)
            assert heads[tab] == [41 + i] and heads[tab + 1] == [42 + i]
            assert heads[tab - 1] == ([30, 70] if len(current) == 60 else [55])
    return {
        "intents": len(current),
        "hash": digest(current),
        "conflicts": sum(len(v) > 1 for v in heads.values()),
        "scalars": scalars,
    }


def control(here, other, node):
    if node == 1:
        with socket.create_server((here, 8234)) as server:
            server.settimeout(12)
            return server.accept()[0]
    deadline = monotonic() + 12
    while True:
        try:
            return socket.create_connection((other, 8234), timeout=4)
        except ConnectionRefusedError:
            if monotonic() > deadline:
                raise
            sleep(0.05)


def sync(node, step):
    here, other = f"192.0.2.{node}", f"192.0.2.{3 - node}"
    initial = sorted([*edits(1), *edits(2)])
    final = sorted(initial + list(edits(3)))
    with control(here, other, node) as conn, conn.makefile("rb") as stream:
        conn.settimeout(20)

        def exchange(value):
            conn.sendall(json.dumps(value).encode() + b"\n")
            return json.loads(stream.readline())

        for engine in ("sqlite", "defra"):
            native = engine == "defra"
            path = Path(engine)
            with (
                closing(
                    NativePeer(KIT, path, here)
                    if native
                    else open_db(engine, KIT, path)
                ) as db,
                socket.socket() as server,
            ):
                confirm(
                    db,
                    list(edits(node))
                    if step == "exchange"
                    else (final if node == 1 else initial),
                    native,
                )
                if native:
                    address, ids = exchange([db.address, db.ids()])
                    if node == 1:
                        db.connect(address)
                else:
                    server.bind((here, 0))
                    server.listen(1)
                    server.settimeout(10)
                    address = tuple(exchange(server.getsockname()))
                target = initial if step == "exchange" else final
                for n in (1, 2):
                    assert exchange([engine, n]) == [engine, n]
                    for sender in (1, 2):
                        if sender != node:
                            if native:
                                db.pull(ids)
                            else:
                                fetch(db, address)
                        elif not native:
                            publish(db, server)
                        assert exchange(sender) == sender
                    state = confirm(db, target, native)
                    # JSON changes SQL tuples to lists. Compare a canonical digest
                    # and allow the independent scalar merge to finish as well.
                    until = monotonic() + 6
                    while exchange(digest(state)) != digest(state):
                        if monotonic() > until:
                            raise AssertionError("the two projections differ")
                        sleep(0.02)
                        state = confirm(db, target, native)
                    log(engine, state, delivery=n)


def log(engine, state, **fields):
    print(
        "GX:"
        + json.dumps(dict(engine=engine, **fields, **state), separators=(",", ":"))
    )


def run(node, step):
    assert node in (1, 2) and Path("/gentrix-peer-image").is_file()
    if step in ("exchange", "resolve"):
        sync(node, step)
        return
    for engine in ("sqlite", "defra"):
        path = Path(engine)
        native = engine == "defra"
        expected = sorted([*edits(1), *edits(2)])
        if step == "offline":
            offline(engine, KIT, path, node)
            expected = list(edits(node))
        elif step == "decide":
            if node == 1:
                with closing(open_db(engine, KIT, path)) as db:
                    confirm(db, expected, native)
                    with transaction(db):
                        db.insert("Intent", list(edits(3)))
                expected = sorted(expected + list(edits(3)))
        else:
            assert step == "cold"
            expected = sorted(expected + list(edits(3)))
        with closing(open_db(engine, KIT, path)) as db:
            log(engine, confirm(db, expected, native))


if __name__ == "__main__":
    run(int(sys.argv[1]), sys.argv[2])
