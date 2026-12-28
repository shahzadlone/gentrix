"""Bounded, synthetic one-note workflow. Never a general terminal proxy."""

from contextlib import contextmanager
from http.client import HTTPSConnection
import json
from pathlib import Path
import re
import secrets
import socket
import shlex
import socketserver
import ssl
import sys
import threading
from time import monotonic

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "frontier/phone"))
from host import Handler, Reader, gateway, workspace
from journey import wait_for

LOCAL = "127.0.0.1"
ORIGIN = "127.0.0.1:18282"


class Notebook:
    def __init__(self, trial):
        self.trial = trial
        self.host = trial.start(bare=True)
        self.file = trial.root / "entries"
        self.file.touch(mode=0o600)
        self.events = []
        self.offer = None
        self.drop = self.removed = False
        self.guard = threading.RLock()
        # One known foreground consumer. It reads records, never evaluates their contents.
        g = self.host.act("take")["grant"]
        self.host.act(
            "send",
            grant=g,
            text=f"stty -echo; printf 'desk:%s\\n' \"$BASHPID\"; while IFS= read -r line; do printf '%s\\n' \"$line\" >> {shlex.quote(str(self.file))}; done",
        )
        self.host.act("release")
        self.pid = trial.inventory()[0].split()[10]
        wait_for(
            lambda: f"desk:{self.pid}" in self.host.state()["panes"][0]["text"],
            "ready note consumer",
        )

    def inventory(self):
        (row,) = self.trial.inventory()
        return row.split()

    def approve(self, lifetime=60):
        with self.guard:
            state = self.host.state()
            row = self.inventory()
            assert (
                not self.removed
                and not state["parked"]
                and row[4] == "free"
                and row[10] == self.pid
            )
            self.offer = (
                secrets.token_hex(16),
                state["revision"],
                row[8],
                monotonic() + lifetime,
            )

    def release(self):
        self.offer = None

    def submit(self, generation, record):
        # The keeper compares the generation from the idle observation at grant
        # time. Even a takeover followed by release makes the approval stale.
        with socket.socket(socket.AF_UNIX) as link:
            link.settimeout(2)
            link.connect(str(self.trial.root / "control"))
            with link.makefile("rb") as reader:

                def exchange(line):
                    link.sendall((line + "\n").encode())
                    return reader.readline().decode().split()

                epoch = self.trial.epoch
                joined = exchange(f"join-v1 0 {epoch}")
                if (
                    joined[:2] != ["screen", epoch]
                    or joined[6] != self.pid
                    or joined[4] != generation
                ):
                    return "denied"
                answer = exchange(f"writer {generation}")
                if answer[:1] != ["granted"]:
                    return "denied"
                data = record.encode() + b"\r"
                reply = exchange(f"key {answer[1]} 1 {data.hex()}")
                return "written" if reply == ["written", str(len(data))] else "unknown"

    def receipt(self, key):
        for line in self.file.read_text().splitlines(keepends=True):
            if line.startswith(key + ":") and line.endswith("\n"):
                return line.split(":", 1)[1].rstrip("\n")
        return None

    def act(self, msg):
        if self.removed:
            return dict(result="removed")
        op = msg["op"]
        if op == "status":
            state = self.host.state()
            if (
                self.offer
                and self.inventory()[8] == self.offer[2]
                and monotonic() < self.offer[3]
                and state["revision"] == self.offer[1]
            ):
                return dict(result="ready", id=self.offer[0])
            if self.offer:
                self.release()
            return dict(result="parked" if state["parked"] else "reader")
        key = msg["id"]
        if op == "leave":
            if self.offer and self.offer[0] == key:
                self.release()
            return dict(result="reader")
        received = self.receipt(key)
        if received is not None:
            if op == "send" and msg["note"].encode().hex() != received:
                return dict(result="denied")
            return dict(result="saved")
        if op == "receipt":
            return dict(result="unknown")
        if not self.offer or key != self.offer[0]:
            return dict(result="denied")
        _, revision, generation, expires = self.offer
        self.release()
        if monotonic() >= expires or self.host.state()["revision"] != revision:
            return dict(result="denied")
        status = self.submit(generation, key + ":" + msg["note"].encode().hex())
        if status != "written":
            return dict(result=status)
        wait_for(lambda: self.receipt(key), "foreground receipt")
        return dict(result="saved")


def body(handler, origin):
    n = handler.headers.get("Content-Length", "")
    if (
        handler.path != "/note"
        or handler.headers.get("Origin") != origin
        or handler.headers.get_content_type() != "application/json"
        or not n.isdecimal()
        or len(n) > 4
        or not 0 < int(n) <= 2048
    ):
        return None
    return handler.rfile.read(int(n))


class Actions(Reader):
    def do_GET(self):
        self.send_error(405)

    def do_POST(self):
        s = self.server
        raw = body(self, "https://" + s.authority)
        if (
            not raw
            or self.headers.get("Host") != s.authority
            or self.device not in s.enrolled
        ):
            return self.send_error(403)
        try:
            msg = json.loads(raw)
            op = msg["op"]
            if (
                set(msg)
                != dict(
                    status={"op"},
                    send={"op", "id", "note"},
                    receipt={"op", "id"},
                    leave={"op", "id"},
                )[op]
            ):
                raise ValueError()
            if op != "status" and not re.fullmatch("[0-9a-f]{32}", msg["id"]):
                raise ValueError()
            if op == "send":
                note = msg["note"]
                if (
                    not isinstance(note, str)
                    or not note.strip()
                    or len(note.encode()) > 640
                ):
                    raise ValueError()
        except (KeyError, TypeError, ValueError):
            return self.send_error(400)
        with s.guard:
            book = s.book
            out = book.act(msg)
            discard = op == "send" and out["result"] == "saved" and book.drop
            book.events.append(
                dict(
                    op=op,
                    channel=self.channel,
                    tls=self.connection.version(),
                    result=out["result"],
                    reply="cut" if discard else "returned",
                )
            )
            if discard:
                book.drop = False
                self.close_connection = True
                return
        self.reply("application/json", json.dumps(out).encode())


class Relay(Handler):
    # Only reachable via a private Unix socket. The old WebView never receives keys.
    def do_POST(self):
        packet = body(self, "http://" + ORIGIN)
        if not packet or self.headers.get("Host") != ORIGIN:
            return self.send_error(403)
        try:
            with self.server.guard:
                reply = self.server.transport(packet)
        except (OSError, TimeoutError):
            return self.send_error(502)
        self.reply("application/json", reply)


class Bridge(socketserver.ThreadingUnixStreamServer):
    authority = ORIGIN
    page = (HERE / "notes.html").read_bytes()
    daemon_threads = True


@contextmanager
def fixture(binaries):
    with workspace(binaries, Path.cwd(), 5) as trial:
        book = Notebook(trial)
        with gateway(
            trial, LOCAL, Path.cwd(), ("phone",), "nodelay", handler=Actions
        ) as (s, _):
            s.book = book
            s.guard = book.guard
            ctx = ssl.create_default_context(cafile="root.pem")
            ctx.load_cert_chain("phone.pem", "phone.key")
            conn = HTTPSConnection(LOCAL, s.server_port, context=ctx, timeout=5)

            # The lab host closes idle connections after six seconds. Don't
            # reuse one across a long pause or replay a failed POST.
            last_reply = 0

            def send(packet):
                nonlocal last_reply
                if monotonic() - last_reply >= 5:
                    conn.close()
                try:
                    conn.request(
                        "POST",
                        "/note",
                        packet,
                        {
                            "Origin": "https://" + s.authority,
                            "Content-Type": "application/json",
                        },
                    )
                    r = conn.getresponse()
                    data = r.read()
                    if r.status != 200:
                        raise OSError(r.status)
                    last_reply = monotonic()
                    return data
                except OSError:
                    conn.close()
                    raise

            with Bridge("relay", Relay) as bridge:
                bridge.guard = threading.Lock()
                bridge.transport = send
                worker = threading.Thread(target=bridge.serve_forever, daemon=True)
                worker.start()
                try:
                    yield book, s, conn, send
                finally:
                    bridge.shutdown()
                    worker.join()
                    conn.close()
                    with book.guard:
                        book.release()
