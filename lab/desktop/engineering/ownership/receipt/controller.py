"""Trusted lab controller. Only aggregates cross from the scratch directory to the book."""
from hashlib import sha256
import json
import os
import secrets
import subprocess as sp

from appliance import TARGET


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


class Client:
    def __init__(self, path):
        self.path = path
        sp.run(['openssl', 'genpkey', '-algorithm', 'ED25519', '-out', path], check=True)
        der = sp.check_output(['openssl', 'pkey', '-in', path, '-pubout', '-outform', 'DER'])
        assert der[:-32].hex() == '302a300506032b6570032100'
        self.public = der[-32:].hex()
        self.actor = sha256(der[-32:]).hexdigest()

    def sign(self, payload):
        # pkeyutl's Ed25519 one-shot signing requires a seekable input.
        message = self.path.with_suffix('.input')
        raw = encode(payload)
        message.write_bytes(raw)
        try:
            signature = sp.check_output([
                'openssl', 'pkeyutl', '-sign', '-rawin', '-inkey', self.path, '-in', message,
            ], stderr=sp.PIPE)
        finally:
            message.unlink()
        return dict(payload=raw.decode(), signature=signature.hex())


class Controller:
    def __init__(self, root, vm):
        self.vm = vm
        self.keys = [Client(root / name) for name in ('phone', 'tablet', 'spare', 'replacement')]
        self.allowed = self.keys.copy()
        self.path = root / 'witness'
        self.observe([])
        self.start()

    def start(self, expected='ready'):
        if self.vm.vm is None:
            self.vm.start()
        witness = json.loads(self.path.read_bytes()) if self.path.exists() else None
        r = self.vm.ask('trust', keys=[k.public for k in self.allowed], witness=witness)
        allowed = expected if isinstance(expected, tuple) else (expected,)
        assert r['gate'] in allowed, (r['gate'], expected)
        self.session = r['session']
        self.limits = {k: r[k] for k in ('capacity', 'retry_ms', 'reserve')}
        return r['gate']

    def observe(self, rows):
        # Outside the VM disk. Never advance this independent witness merely
        # because a receiver sent back an unfamiliar history.
        witness = dict(count=len(rows), digest=sha256(encode(rows)).hexdigest())
        temp = self.path.with_suffix('.next')
        with temp.open('xb') as f:
            f.write(encode(witness))
            f.flush()
            os.fsync(f.fileno())
        temp.replace(self.path)
        fd = os.open(self.path.parent, os.O_DIRECTORY | os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        self.rows = rows

    def grant(self, key, **extra):
        return self.vm.ask('grant', actor=key.actor, **extra)

    def command(self, key, grant=None, body='Saved note', **overrides):
        return dict(actor=key.actor, target=TARGET, verb='send', session=self.session,
                    reference=secrets.token_hex(16), body=body, base=0, proof='') | (grant or {}) | overrides

    def send(self, key, cmd, fault=''):
        return self.vm.ask('submit', item=key.sign(cmd), fault=fault)

    def lookup(self, key, cmd):
        return self.send(key, self.command(key, verb='lookup', reference=cmd['reference'], body=''))

    def audit(self, prefix, expected=(), uncertain=False):
        rows = self.vm.ask('audit')['rows']
        assert rows[:len(prefix)] == prefix and len({r['_docID'] for r in rows}) == len(rows)
        assert len({r['reference'] for r in rows}) == len(rows)
        tail = rows[len(prefix):]
        assert len(tail) == len(expected) or (uncertain and not tail), (len(tail), len(expected))
        for i, (row, (cmd, doc)) in enumerate(zip(tail, expected), len(prefix)):
            assert row['base'] == i and row['revision'] == i + 1 and row['stamp'] > 0
            assert row['_docID'] and (doc is None or row['_docID'] == doc)
            assert all(row[k] == cmd[k] for k in ('reference', 'actor', 'target', 'body', 'base'))
        return rows

    def record(self, cmd, reply):
        assert reply['result'] == 'inserted' and reply['revision'] == len(self.rows) + 1
        self.observe(self.audit(self.rows, [(cmd, reply['doc'])]))

    def append(self, key, body):
        cmd = self.command(key, self.grant(key), body)
        self.record(cmd, self.send(key, cmd))
        return cmd

    def blocked(self, key, cmd):
        assert self.grant(key) == {'result': 'blocked'}
        assert self.lookup(key, cmd) == {'result': 'blocked'}
        assert self.send(key, cmd | dict(session=self.session)) == {'result': 'blocked'}
