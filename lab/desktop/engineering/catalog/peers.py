"""Disconnected writes, loopback exchange across processes, explicit conflicting heads."""

import json
import multiprocessing as mp
import socket
from collections import defaultdict
from contextlib import ExitStack, closing
from time import monotonic, perf_counter_ns, sleep

from workspace import CLIENTS, Document, active, binding, digest, elapsed, open_db, transaction


def edits(actor):
    for i, client in enumerate(CLIENTS):
        base = 10 * (i + 1)
        tab = 2 * active(client)
        if actor in (1, 2):
            yield base + actor, actor, tab + actor - 1, 40 + i + actor, 0, 0
            yield base + actor + 2, actor, tab - 1, 30 if actor == 1 else 70, 0, 0
        else:
            # Resolution references BOTH competing proposals; no last-arrival winner.
            yield base + 5, 1, tab - 1, 55, base + 3, base + 4


def render(rows):
    by_id = {r[0]: r for r in rows}
    assert len(by_id) == len(rows)
    superseded = set()
    for op, _, target, _, prior, other in rows:
        for parent in (prior, other):
            if parent:
                assert parent < op and by_id[parent][2] == target
                superseded.add(parent)
    heads = defaultdict(list)
    for op, _, target, split, _, _ in rows:
        if op not in superseded:
            heads[target].append(split)
    return {target: sorted(options) for target, options in heads.items()}


def offline(engine, kit, path, actor):
    with closing(open_db(engine, kit, path, new=True)) as db:
        db.create("Intent", "Scalar")
        with transaction(db):
            db.insert("Intent", list(edits(actor)))
            if engine == "defra":
                db.insert("Scalar", [(2 * active(name) - 1, 50) for name in CLIENTS])
        if engine == "defra":
            # Compare a mutable scalar CRDT with the application's immutable proposal log.
            with transaction(db):
                rows = db.query("{ Scalar { _docID target } }")["Scalar"]
                for row in rows:
                    split = 30 if actor == 1 else 70
                    doc = row["_docID"]
                    db.query(f'mutation {{ update_Scalar(docID:"{doc}",input:{{split:{split}}}) {{ target }} }}')
    with closing(open_db(engine, kit, path)) as db, db.reading():
        assert sorted(db.rows("Intent")) == list(edits(actor))
        if engine == "defra":
            assert {s for _, s in db.rows("Scalar")} == {30 if actor == 1 else 70}


class NativePeer(Document):
    def __init__(self, kit, path, host="127.0.0.1"):
        self.ffi, self.lib = binding(kit, False)
        self.null = self.ffi.NULL
        opts = self.ffi.new("NodeInitOptions *")
        folder = self.ffi.new("char[]", bytes(path / "store"))
        opts.db_path = folder
        prefix = f"/ip4/{host}/tcp/"
        init = self.lib.new_node_with_p2p(opts[0], (prefix + "0").encode())
        self.check(init)
        self.node = init.node_ptr
        self.consume(self.lib.p2p_add_collections(self.node, self.null, b'["Intent","Scalar"]'))
        info = json.loads(self.consume(self.lib.p2p_peer_info(self.node, self.null)))
        self.address = next(addr for addr in info if addr.startswith(prefix) and "/p2p/" in addr)

    def ids(self):
        with self.reading():
            return {table: [r["_docID"] for r in self.query(f"{{ {table} {{ _docID }} }}")[table]]
                    for table in ("Intent", "Scalar")}

    def connect(self, address):
        self.consume(self.lib.p2p_connect(self.node, self.null, address.encode()))

    def pull(self, manifest):
        for table, docs in manifest.items():
            self.consume(self.lib.p2p_sync_documents(self.node, self.null, table.encode(), json.dumps(docs).encode()))


def publish(db, listener):
    with db.reading():
        data = json.dumps(db.rows("Intent"), separators=(",", ":")).encode()
    stream, _ = listener.accept()
    with stream:
        stream.sendall(data)


def fetch(db, address):
    with socket.create_connection(address, timeout=5) as stream, stream.makefile("rb") as f:
        incoming = json.load(f)
    with transaction(db):
        known = {row[0]: row for row in db.rows("Intent")}
        changes = []
        for edit in incoming:
            op = edit[0]
            if op in known:
                assert known[op] == tuple(edit)
            else:
                known[op] = tuple(edit)
                changes.append(edit)
        if changes:
            db.insert("Intent", changes)


def serve(link, engine, kit, path):
    native = engine == "defra"
    with link, ExitStack() as resources:
        if native:
            db = resources.enter_context(closing(NativePeer(kit, path)))
            link.send((db.address, db.ids()))
        else:
            db = resources.enter_context(closing(open_db(engine, kit, path)))
            listener = resources.enter_context(socket.socket())
            listener.settimeout(5)
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            link.send((listener.getsockname(), None))
        while True:
            cmd, arg = link.recv()
            answer = None
            if cmd == "stop":
                return
            if cmd == "connect":
                db.connect(arg)
            elif cmd == "publish":
                publish(db, listener)
            elif cmd == "pull":
                db.pull(arg) if native else fetch(db, arg)
            elif cmd == "resolve":
                with transaction(db):
                    db.insert("Intent", list(edits(3)))
                answer = db.ids() if native else None
            elif cmd == "read":
                with db.reading():
                    answer = sorted(db.rows("Intent")), sorted(db.rows("Scalar"))
            else:
                raise ValueError(cmd)
            link.send(answer)


def answer(link):
    if not link.poll(12):
        raise TimeoutError("peer did not reply")
    return link.recv()


def rpc(link, command, arg=None):
    link.send((command, arg))
    return answer(link)


def compare(links, expected):
    deadline = monotonic() + 4
    while True:
        (left, lscalar), (right, rscalar) = [rpc(link, "read") for link in links]
        if left == right == expected and lscalar == rscalar:
            return left, lscalar
        if monotonic() > deadline:
            raise AssertionError((len(left), len(right), len(expected), lscalar, rscalar))
        sleep(.02)  # asynchronous native merge, not a fixed delay before declaring success


def exercise(engine, kit, root):
    paths = [root / f"peer-{actor}" for actor in (1, 2)]
    for actor, path in enumerate(paths, 1):
        offline(engine, kit, path, actor)
    ctx = mp.get_context("spawn")
    links, processes = [], []
    try:
        for path in paths:
            local, remote = ctx.Pipe()
            worker = ctx.Process(target=serve, args=(remote, engine, kit, path))
            worker.start()
            remote.close()
            processes.append(worker)
            links.append(local)
        info = [answer(link) for link in links]
        for actor, link in enumerate(links, 1):
            assert rpc(link, "read")[0] == list(edits(actor))

        def transfer(src, dst):
            address, manifest = info[src]
            if engine == "sqlite":
                links[src].send(("publish", None))
                rpc(links[dst], "pull", address)
                answer(links[src])
            else:
                rpc(links[dst], "pull", manifest)

        expected = sorted([*edits(1), *edits(2)])
        t = perf_counter_ns()
        if engine == "defra":
            assert set(info[0][1]["Scalar"]) == set(info[1][1]["Scalar"])
            rpc(links[0], "connect", info[1][0])
        transfer(0, 1)
        transfer(1, 0)
        received, scalar = compare(links, expected)
        synced_ms = elapsed(t)
        pending = render(received)
        assert len(pending) == 3 * len(CLIENTS)
        transfer(0, 1)
        transfer(1, 0)
        assert compare(links, expected) == (received, scalar)
        t = perf_counter_ns()
        info[0] = info[0][0], rpc(links[0], "resolve")
        transfer(0, 1)
        final = sorted(expected + list(edits(3)))
        received, last = compare(links, final)
        resolved_ms = elapsed(t)
        assert scalar == last
        confirmed = render(received)
        for link in links:
            link.send(("stop", None))
        for worker in processes:
            worker.join(timeout=8)
            assert worker.exitcode == 0
    finally:
        for worker in processes:
            if worker.is_alive():
                worker.kill()
                worker.join()
        for link in links:
            link.close()
    for path in paths:
        with closing(open_db(engine, kit, path)) as db, db.reading():
            assert sorted(db.rows("Intent")) == final
            assert sorted(db.rows("Scalar")) == scalar
    clients = {}
    native = dict(scalar)
    for i, client in enumerate(CLIENTS):
        tab = 2 * active(client)
        assert pending[tab - 1] == [30, 70] and confirmed[tab - 1] == [55]
        assert pending[tab] == confirmed[tab] == [41 + i]
        assert pending[tab + 1] == confirmed[tab + 1] == [42 + i]
        if engine == "defra":
            assert native[tab - 1] in (30, 70)
        clients[client] = {"disjoint": [confirmed[tab][0], confirmed[tab + 1][0]],
                           "pending": pending[tab - 1], "resolved": confirmed[tab - 1][0],
                           "native_scalar": native.get(tab - 1)}
    return {"exchange_ms": synced_ms, "resolution_ms": resolved_ms, "before": len(expected),
            "after": len(final), "sha256": digest(received), "clients": clients}
