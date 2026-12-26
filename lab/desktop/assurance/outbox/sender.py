"""One restartable sender. The display never supplies an ID or a retry envelope."""

import json
import os
import socket
import sqlite3
import ssl
import subprocess as sp
import sys
from contextlib import closing
from pathlib import Path

PEER = Path(__file__).resolve().parents[2] / "resilience/peer"
sys.path.insert(0, str(PEER))
from probe import call


def isolated():
    return (
        __debug__
        and os.getenv("DISPLAY") in (":805", ":806")
        and os.getenv("DISPLAY") == os.getenv("GENTRIX_PRIVATE_DISPLAY")
        and [name for _, name in socket.if_nameindex()] == ["lo"]
    )


def connect(root):
    db = sqlite3.connect(root / "sender.sqlite")
    db.execute("PRAGMA synchronous=FULL")
    return db


def initialize(db):
    db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE workspace (tree TEXT NOT NULL);
        INSERT INTO workspace VALUES ('Ridge');
        CREATE TABLE outbox (id INTEGER PRIMARY KEY, payload TEXT NOT NULL,
                             state TEXT NOT NULL DEFAULT 'unknown');
    """)


def selected(db):
    return db.execute("SELECT tree FROM workspace").fetchone()[0]


def draft(root, tree):
    checkout = root / tree
    branch = sp.check_output(
        ["git", "symbolic-ref", "--short", "HEAD"], cwd=checkout, text=True
    ).strip()
    assert branch == tree
    return dict(
        json.loads((checkout / "review.json").read_text()), place="Studio / " + branch
    )


def exchange(root, db, context, action, ports):
    if action == "send":
        with db:
            db.execute("BEGIN IMMEDIATE")
            payload = json.dumps(draft(root, selected(db)), ensure_ascii=False)
            key = db.execute(
                "INSERT INTO outbox(payload) VALUES (?)", (payload,)
            ).lastrowid
    else:
        assert action == "recover"
        # The study keeps at most one unresolved review, even while sending a
        # separate review from the second checkout.
        [(key, payload)] = db.execute(
            "SELECT id,payload FROM outbox WHERE state IN ('unknown','held')"
        )

    request = dict(json.loads(payload), id=key)
    original = request["place"].removeprefix("Studio / ")
    trace = []

    def request_reply(op):
        try:
            reply, _ = call(context, ports[original], request, op)
        except ConnectionRefusedError:
            reply = "offline"
        trace.append([key, original, op, reply])
        return reply

    if action == "send":
        reply = request_reply("deliver")
    else:
        reply = request_reply("lookup")
        if reply == "absent":
            # The user may have changed worktrees DURING the lookup. Don't
            # resend on their behalf from a different context.
            reply = request_reply("deliver") if selected(db) == original else "held"
    if reply not in ("unknown", "offline"):
        with db:
            db.execute("UPDATE outbox SET state=? WHERE id=?", (reply, key))
    return trace


def serve(root):
    context = ssl.create_default_context(cafile=str(root / "ca.pem"))
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(root / "Gents.pem", root / "Gents.key")
    with closing(connect(root)) as db:
        for line in sys.stdin:
            action, ports = json.loads(line)
            print(json.dumps(exchange(root, db, context, action, ports)), flush=True)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    if not isolated() or root.parent != Path.home():
        raise SystemExit("Use the private outbox launcher")
    serve(root)
