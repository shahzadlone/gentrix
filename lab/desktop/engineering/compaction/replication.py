"""Independent disk-backed peers. Control carries addresses, manifests and proofs, not remote rows."""

import json
import multiprocessing as mp
import socket
from contextlib import ExitStack, closing
from itertools import batched
from time import monotonic, perf_counter_ns, sleep

from journal import DefraDB, admit, binding, digest, elapsed, encode, heads, open_store, seed, snapshot, transaction
from restore import check_views


class Native(DefraDB):
    """Only replicate immutable envelopes. The application journal is never a P2P collection."""

    def __init__(self, kit, path):
        self.ffi, self.lib = binding(kit, False)
        self.null = self.ffi.NULL
        opts = self.ffi.new('NodeInitOptions *')
        folder = self.ffi.new('char[]', bytes(path / 'db'))
        opts.db_path = folder
        prefix = '/ip4/127.0.0.1/tcp/'
        result = self.lib.new_node_with_p2p(opts[0], (prefix + '0').encode())
        self.check(result)
        self.node = result.node_ptr
        self.consume(self.lib.p2p_add_collections(self.node, self.null, b'["Parcel"]'))
        addresses = json.loads(self.consume(self.lib.p2p_peer_info(self.node, self.null)))
        self.address = next(item for item in addresses if item.startswith(prefix) and '/p2p/' in item)

    def connect(self, address):
        self.consume(self.lib.p2p_connect(self.node, self.null, address.encode()))

    def publish(self, packets):
        fields = ','.join('{body:' + encode(item) + '}' for item in packets)
        with transaction(self):
            rows = self.query(f'mutation {{ add_Parcel(input:[{fields}]) {{ _docID }} }}')['add_Parcel']
        assert len(rows) == len(packets)
        return [row['_docID'] for row in rows]

    def pull(self, manifest):
        self.consume(self.lib.p2p_sync_documents(self.node, self.null, b'Parcel', encode(manifest).encode()))
        deadline = monotonic() + 5
        while True:
            with self.reading():
                items = self.query('{ Parcel { _docID body } }')['Parcel']
            known = {item['_docID']: item['body'] for item in items}
            if all(key in known for key in manifest):
                return [row for key in manifest for row in json.loads(known[key])]
            if monotonic() > deadline:
                raise TimeoutError('native manifest not visible')
            sleep(.005)


def describe(rows):
    return {'rows': len(rows), 'sha256': digest(rows), 'heads': heads(rows)}


def receive(address):
    with socket.create_connection(address, timeout=10) as conn, conn.makefile('rb') as stream:
        size = int.from_bytes(stream.read(4), 'big')
        frame = stream.read(size)
    if len(frame) != size:
        raise EOFError('interrupted frame')
    return json.loads(frame)


def peer(link, path, engine, kit, mode, side, local, decision):
    native = mode in ('single', 'bundle')
    with closing(open_store(engine, kit, path, new=True)) as db:
        seed(db, local)
        if native:
            db.consume(db.lib.add_schema(db.node, db.null, b'type Parcel { body: String }'))
    with link, ExitStack() as resources:
        db = resources.enter_context(closing(Native(kit, path) if native else open_store(engine, kit, path)))
        if native:
            address = db.address
        else:
            server = resources.enter_context(socket.create_server(('127.0.0.1', 0)))
            server.settimeout(10)
            address = server.getsockname()
        link.send((address, describe(snapshot(db))))
        while True:
            action, value = link.recv()
            answer = None
            if action == 'stop':
                return
            if action == 'connect':
                db.connect(value)
            elif action == 'prepare':
                rows = snapshot(db)
                if mode != 'full':
                    rows = [item for item in rows if item[5] == ('decision' if value else side)]
                if native:
                    packets = [encode(chunk) for chunk in batched(rows, 1 if mode == 'single' else len(rows))]
                    manifest = db.publish(packets)
                    answer = {'rows': len(rows), 'bytes': sum(len(p) for p in packets), 'manifest': manifest}
                else:
                    frame = encode(rows).encode()
                    answer = {'rows': len(rows), 'bytes': len(frame), 'manifest': None}
            elif action == 'send':
                conn, _ = server.accept()
                with conn:
                    conn.sendall(len(frame).to_bytes(4, 'big'))
                    conn.sendall(frame[:len(frame) // 2] if value else frame)
            elif action == 'pull':
                start = perf_counter_ns()
                try:
                    rows = db.pull(value) if native else receive(value)
                except EOFError:
                    answer = {'refused': 'interrupted frame'}
                else:
                    wire = elapsed(start)
                    start = perf_counter_ns()
                    added = admit(db, rows)
                    answer = {'receive_ms': wire, 'apply_ms': elapsed(start), 'added': added}
            elif action == 'decide':
                answer = admit(db, decision)
            elif action == 'proof':
                answer = describe(snapshot(db))
            else:
                raise ValueError(action)
            link.send(answer)


def answer(link):
    if not link.poll(30):
        raise TimeoutError('peer response')
    return link.recv()


def rpc(link, action, value=None):
    link.send((action, value))
    return answer(link)


def exchange(engine, kit, folder, data, mode, turn):
    folder.mkdir()
    native = mode in ('single', 'bundle')
    ctx = mp.get_context('spawn')
    pending = data['base'] + data['left'] + data['right']
    final = pending + data['decision']
    conflict, confirmed = describe(pending), describe(final)
    assert conflict['heads'] == {a[1]: [a[0], b[0]] for a, b in zip(data['left'], data['right'], strict=True)}
    assert confirmed['heads'] == {d[1]: [d[0]] for d in data['decision']}
    paths = [folder / key for key in ('left', 'right')]
    links, workers, isolated = [], [], []
    result = {'mode': mode, 'turn': turn}
    count = len(data['decision'])
    try:
        for side, path in zip(('left', 'right'), paths, strict=True):
            local = data['base'] + data[side]
            a, b = ctx.Pipe()
            worker = ctx.Process(target=peer, args=(b, path, engine, kit, mode, side, local,
                                                    data['decision'] if side == 'left' else None))
            worker.start()
            b.close()
            links.append(a)
            workers.append(worker)
            isolated.append(describe(local))
        info = [answer(link) for link in links]
        assert [proof for address, proof in info] == isolated

        def transfer(src, prepared, truncate=False):
            if not native:
                links[src].send(('send', truncate))
            arg = prepared['manifest'] if native else info[src][0]
            result = rpc(links[1 - src], 'pull', arg)
            if not native:
                answer(links[src])
            return result

        def verify(expected):
            for link in links:
                assert rpc(link, 'proof') == expected

        start = perf_counter_ns()
        staged = [rpc(link, 'prepare') for link in links]
        result['stage_ms'] = elapsed(start)
        if not native:
            # Interrupt a batch of genuinely unseen operations, not a replay.
            assert transfer(0, staged[0], truncate=True) == {'refused': 'interrupted frame'}
            assert rpc(links[1], 'proof') == isolated[1]
            result['truncated'] = 'refused'
        start = perf_counter_ns()
        if native:
            rpc(links[0], 'connect', info[1][0])
            result['connect_ms'] = elapsed(start)
        result['first'] = [transfer(i, staged[i]) for i in (0, 1)]
        verify(conflict)
        result['exchange_ms'] = round(result['stage_ms'] + elapsed(start), 4)
        assert [v['added'] for v in result['first']] == [count, count]
        result.update(payload_bytes=sum(v['bytes'] for v in staged), rows_sent=sum(v['rows'] for v in staged),
                      envelopes=sum(len(v['manifest']) if native else 1 for v in staged),
                      pending_sha256=conflict['sha256'], conflicts=len(conflict['heads']))
        start = perf_counter_ns()
        result['repeat'] = [transfer(i, staged[i]) for i in (0, 1)]
        verify(conflict)
        result['repeat_ms'] = elapsed(start)
        assert [v['added'] for v in result['repeat']] == [0, 0]
        start = perf_counter_ns()
        assert rpc(links[0], 'decide') == count
        packet = rpc(links[0], 'prepare', True)
        result['decision'] = transfer(0, packet)
        verify(confirmed)
        result['resolve_ms'] = elapsed(start)
        assert result['decision']['added'] == count
        result.update(decision_bytes=packet['bytes'], decision_rows=packet['rows'])
        for link in links:
            link.send(('stop', None))
        for worker in workers:
            worker.join(8)
            assert worker.exitcode == 0
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.kill()
                worker.join()
        for link in links:
            link.close()
    for path in paths:
        with closing(open_store(engine, kit, path)) as db:
            assert admit(db, data['left'] + data['right']) == 0
            restored = snapshot(db)
            assert encode(restored) == encode(final)
            check_views(db, final)
    result.update(sha256=digest(restored), rows=len(restored), late_added=0)
    return result
