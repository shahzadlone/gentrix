"""One disposable test desk, one writer. No enrollment, gateway or runtime."""

from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from socketserver import ThreadingUnixStreamServer
import sqlite3
import sys
from threading import Event


ROOT = Path(__file__).parent
KEY = re.compile(r"[0-9a-f]{32}")


def database():
    return closing(sqlite3.connect("desk.db"))


def checkpoint(phase):
    # Out-of-band barrier for the parent to cut the network and kill this
    # process. No test commands or simulated failures on the HTTP interface.
    if phase == sys.argv[2]:
        print(phase, flush=True)
        Event().wait()


class Desk(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, data, kind="application/json"):
        if kind == "application/json":
            data = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/":
            return self.reply(
                200, (ROOT / "post.html").read_bytes(), "text/html; charset=utf-8"
            )
        if self.path == "/shell.js":
            return self.reply(200, (ROOT / "shell.js").read_bytes(), "text/javascript")
        with database() as db:
            if not db.execute("SELECT enabled FROM writer").fetchone()[0]:
                return self.reply(403, {"error": "revoked"})
            if self.path == "/access":
                return self.reply(200, {"enabled": True})
            if self.path.startswith("/receipt/"):
                key = self.path.removeprefix("/receipt/")
                row = db.execute(
                    "SELECT serial, note FROM log WHERE id=?", (key,)
                ).fetchone()
                if row:
                    return self.reply(200, dict(id=key, serial=row[0], note=row[1]))
                if KEY.fullmatch(key):
                    return self.reply(404, dict(id=key, error="absent"))
            self.reply(404, {"error": "unknown"})

    def do_POST(self):
        if (
            self.path != "/log"
            or self.headers.get("Content-Type") != "application/json"
        ):
            return self.reply(400, {"error": "request"})
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 4096:
                raise ValueError
            body = json.loads(self.rfile.read(size))
            key, note = body["id"], body["note"]
            if (
                not KEY.fullmatch(key)
                or not isinstance(note, str)
                or not 0 < len(note) <= 240
                or not note.strip()
            ):
                raise ValueError
            note.encode()
        except (KeyError, ValueError, TypeError):
            return self.reply(400, {"error": "body"})

        with open("arrivals", "a") as audit:
            print(key, file=audit)
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT enabled FROM writer").fetchone()[0]:
                return self.reply(403, {"error": "revoked"})
            created = db.execute(
                "INSERT INTO log(id,note) VALUES (?,?) ON CONFLICT(id) DO NOTHING",
                (key, note),
            ).rowcount
            serial, original = db.execute(
                "SELECT serial,note FROM log WHERE id=?", (key,)
            ).fetchone()
            if original != note:
                return self.reply(409, {"error": "different note"})
            checkpoint("before-commit")
            db.commit()
            checkpoint("after-commit")
        self.reply(201 if created else 200, dict(id=key, serial=serial, note=note))


if __name__ == "__main__":
    with database() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS writer (slot INTEGER PRIMARY KEY, enabled INTEGER NOT NULL);
            INSERT OR IGNORE INTO writer VALUES (1,1);
            CREATE TABLE IF NOT EXISTS log (serial INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, note TEXT NOT NULL);
        """)
    if sys.argv[1] == "android":
        server = ThreadingUnixStreamServer("desk.sock", Desk)
    else:
        server = ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Desk)
    with server:
        print(getattr(server, "server_port", "android"), flush=True)
        server.serve_forever()
