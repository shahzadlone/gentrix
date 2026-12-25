"""Disposable agent inbox. Scope, expiry and the recipient generation are receiver-owned."""

import json
import os
import signal
import sqlite3
import ssl
import sys
from contextlib import closing
from pathlib import Path
from socket import if_nameindex
from socketserver import BaseRequestHandler, ThreadingTCPServer
from threading import Barrier
from time import time


def store(root):
    db = sqlite3.connect(root / "receiver.sqlite", timeout=5)
    db.execute("PRAGMA synchronous=FULL")
    return db


def initialize(root):
    with closing(store(root)) as db:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE route (sender TEXT, place TEXT, recipient TEXT, generation INTEGER,
                            revision INTEGER, until INTEGER, allowed INTEGER);
        INSERT INTO route VALUES ('Gents','Studio / Ridge','Robin',7,42,unixepoch()+3600,1);
        CREATE TABLE inbox (sender TEXT, id INTEGER, envelope TEXT, PRIMARY KEY(sender,id));
        """)


def gate(db, sender, request):
    actor, place, target, generation, revision, expires, allowed = db.execute(
        "SELECT * FROM route"
    ).fetchone()
    if (
        not allowed
        or actor != sender
        or request["place"] != place
        or request["recipient"] != target
    ):
        return "not granted"
    if time() >= expires:
        return "expired"
    if request["generation"] != generation:
        return "replaced"
    if request["revision"] != revision:
        return "changed"
    return "eligible"


def stop_at(fault, phase):
    if fault == phase:
        print(phase, flush=True)
        os.kill(os.getpid(), signal.SIGKILL)


def accept(server, sender, message):
    request = message["request"]
    body = json.dumps(
        request, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    key = (sender, request["id"])
    with closing(store(server.root)) as db:
        if server.mode == "pause":
            print(gate(db, sender, request), flush=True)
            assert sys.stdin.readline().strip() == "continue"
        if server.mode == "race":
            server.barrier.wait(timeout=5)
        with db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute(
                "SELECT envelope FROM inbox WHERE sender=? AND id=?", key
            ).fetchone()
            if old:
                return "recorded" if old[0] == body else "conflict"
            if message["op"] == "lookup":
                return "absent"
            assert message["op"] == "deliver"
            decision = gate(db, sender, request)
            if decision != "eligible":
                return decision
            db.execute("INSERT INTO inbox VALUES(?,?,?)", (*key, body))
            stop_at(server.mode, "before")
        stop_at(server.mode, "after")
    return "queued"


class Receiver(BaseRequestHandler):
    def handle(self):
        self.request.settimeout(8)
        with self.server.context.wrap_socket(self.request, server_side=True) as stream:
            sender = dict(
                part for group in stream.getpeercert()["subject"] for part in group
            )["commonName"]
            with stream.makefile("rb") as incoming:
                request = json.loads(incoming.readline(8192))
            reply = accept(self.server, sender, request)
            stream.sendall((reply + "\n").encode())


if __name__ == "__main__":
    root = Path(sys.argv[1])
    if (
        not __debug__
        or root.parent != Path.home()
        or [name for _, name in if_nameindex()] != ["lo"]
    ):
        raise SystemExit("Use isolated network and scratch home")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(root / "studio.pem", root / "studio.key")
    context.load_verify_locations(cafile=root / "ca.pem")
    context.verify_mode = ssl.CERT_REQUIRED
    with ThreadingTCPServer(("127.0.0.1", 0), Receiver) as server:
        server.context = context
        server.root = root
        server.mode = sys.argv[2]
        server.barrier = Barrier(4)
        print(server.server_address[1], flush=True)
        server.serve_forever()
