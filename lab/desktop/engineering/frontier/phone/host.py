"""Synthetic host only. Authenticate the device separately from each one-row permission."""

from contextlib import contextmanager
import hashlib
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import secrets
import ssl
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from advance.roam.trial import (
    Handler,
    FIELDS,
    REQUEST_CAP,
    REPLY_CAP,
    reader,
    workspace,
)

ADDRESS = "192.0.2.1"


def identity(der):
    return "device:" + hashlib.sha256(der).hexdigest()


class Reader(Handler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        self.mode = self.server.mode
        self.disable_nagle_algorithm = self.mode == "nodelay"
        # BaseHTTPRequestHandler flushes after each request. Keep header and
        # small JSON body together instead of two separate TLS writes.
        if self.mode == "batched":
            self.wbufsize = 8192
        super().setup()

    def handle(self):
        self.connection.settimeout(6)
        try:
            self.connection.do_handshake()
            self.device = identity(self.connection.getpeercert(binary_form=True))
            with self.server.guard:
                self.server.connections += 1
                self.channel = self.server.connections
            super().handle()
        except (ssl.SSLError, ConnectionError, TimeoutError):
            # Chromium can leave speculative sockets unused or close a TLS stream.
            return

    def do_GET(self):
        if self.device not in self.server.enrolled:
            return self.send_error(403)
        return super().do_GET()

    def do_POST(self):
        server = self.server
        if (
            self.path != "/inspect"
            or self.headers.get("Origin") != "https://" + server.authority
            or self.headers.get("Host") != server.authority
            or self.headers.get("Content-Type") != "application/json"
        ):
            return self.send_error(403)
        size = self.headers.get("Content-Length", "")
        if not size.isdecimal() or len(size) > 4 or not 0 < int(size) <= REQUEST_CAP:
            return self.send_error(413)
        try:
            msg = json.loads(self.rfile.read(int(size)))
        except ValueError:
            return self.send_error(400)
        op = msg.get("op") if isinstance(msg, dict) else None
        if (
            not isinstance(op, str)
            or op not in FIELDS
            or msg.keys() - {"op"} != FIELDS[op]
        ):
            return self.send_error(400)
        # The device cannot name a recipient. Revocation also applies on a warm TLS connection.
        with server.guard:
            device = server.enrolled.get(self.device)
            event = dict(
                device=device,
                op=op,
                channel=self.channel,
                mode=self.mode,
                tls=self.connection.version(),
            )
            if not device:
                server.events.append(dict(event, result="revoked"))
                return self.send_error(403)
            if op != "list":
                msg["recipient"] = self.device
            if op == "read":
                # The Rust pin denotes file content, not a unique approval. One
                # ticket per grant prevents an old tap spending a later grant.
                ticket = msg["pin"]
                if ticket == server.consumed.get(device) and ticket:
                    server.events.append(dict(event, result="already spent"))
                    return self.send_error(409)
                recipient, issued, pin = server.offer
                if self.device != recipient or ticket != issued:
                    server.events.append(dict(event, result="stale offer"))
                    return self.reply(
                        "application/json", b'{"error":"selection expired"}'
                    )
                msg["pin"] = pin
            with socket.socket(socket.AF_UNIX) as peer:
                peer.settimeout(2)
                peer.connect(str(server.inspector))
                peer.sendall(json.dumps(msg).encode() + b"\n")
                with peer.makefile("rb") as stream:
                    raw = stream.readline(REPLY_CAP + 1)
            if not raw.endswith(b"\n") or len(raw) > REPLY_CAP:
                return self.send_error(502)
            result = json.loads(raw)
            event.update(result=result.get("error", "ok"), bytes=len(raw) - 1)
            if op == "selected":
                event["shared"] = result.get("shared", False)
                if event["shared"]:
                    assert (
                        self.device == server.offer[0]
                        and result["pin"] == server.offer[2]
                    )
                    result["pin"] = server.offer[1]
                else:
                    result.pop("pin", None)
                raw = json.dumps(result).encode() + b"\n"
                event["bytes"] = len(raw) - 1
            if op == "read" and "row" in result:
                server.consumed[device] = ticket
                server.offer = (None, None, None)
            if op == "read" and "row" in result and server.drop:
                server.drop = False
                server.events.append(dict(event, result="discarded"))
                self.close_connection = True
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            server.events.append(event)
        self.reply("application/json", raw[:-1])


@contextmanager
def gateway(t, address, certs, devices, mode, *, handler=Reader):
    ids = {
        name: identity(ssl.PEM_cert_to_DER_cert((certs / (name + ".pem")).read_text()))
        for name in devices
    }
    with ThreadingHTTPServer((address, 0), handler) as s:
        s.guard = threading.Lock()
        s.mode = mode
        s.inspector = t.root / "inspect"
        s.offer = (None, None, None)
        s.consumed = {}
        s.page = reader(
            # A reconnect pays for TCP, TLS and the device's certificate
            # broker. Do not use the plain loopback fixture's 700 ms budget.
            deadline_ms=3000,
            response_check="""if (reply.status === 403) {
      nav.replaceChildren(); title.textContent = '';
      throw new DOMException('Device access ended. Pair again at the host.', 'NotAllowedError');
    }
    if (reply.status === 409) {
      throw new DOMException('Read already used. Refresh before requesting a new share.', 'NotAllowedError');
    }"""
        )
        s.authority = f"{address}:{s.server_port}"
        s.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        s.context.minimum_version = ssl.TLSVersion.TLSv1_3
        s.context.load_cert_chain(certs / "host.pem", certs / "host.key")
        s.context.load_verify_locations(certs / "root.pem")
        s.context.verify_mode = ssl.CERT_REQUIRED
        s.socket = s.context.wrap_socket(
            s.socket, server_side=True, do_handshake_on_connect=False
        )
        s.events, s.connections, s.drop = [], 0, False
        s.enrolled = {v: k for k, v in ids.items()}
        worker = threading.Thread(target=s.serve_forever, daemon=True)
        worker.start()
        try:
            yield s, ids
        finally:
            s.shutdown()
            worker.join()


def select_data(host):
    files = host.act("launch", host="home", tool="files")["panes"][1]
    return host.act("open", pane=files["id"], pin=files["pin"])["panes"][2]["id"]


def share(s, host, device, pane, index):
    assert device in s.enrolled
    p = host.state()["panes"][2]
    if p["selected"] != index:
        p = host.act("select", pane=pane, row=index)["panes"][2]
    host.act("share", recipient=device, pane=pane, pin=p["pin"])
    s.offer = (device, secrets.token_hex(16), p["pin"])


def run(t, dest):
    host = t.start()
    original = t.inventory()[0].split()[10]
    pane = select_data(host)
    with gateway(t, ADDRESS, Path.cwd(), ("phone", "tablet"), "batched") as (s, ids):
        print(s.server_port, flush=True)
        for command in sys.stdin:
            op, *args = command.split()
            with s.guard:
                if op == "mode":
                    assert args[0] in ("default", "nodelay", "batched")
                    s.mode = args[0]
                elif op == "share":
                    name, index = args
                    share(s, host, ids[name], pane, int(index))
                elif op == "revoke":
                    s.enrolled.pop(ids[args[0]])
                elif op == "restart":
                    t.disconnect(crash=True)
                    host = t.start()
                elif op in ("park", "recover"):
                    host.act(op)
                elif op == "drop":
                    s.drop = True
                elif op == "finish":
                    assert (
                        t.inventory()[0].split()[10] == original
                        and not host.state()["writer"]
                    )
                    assert all(e["tls"] == "TLSv1.3" for e in s.events)
                    reads = [e["result"] for e in s.events if e["op"] == "read"]
                    assert [r for r in reads if r != "already spent"] == [
                        "stale offer",
                        "discarded",
                        "ok",
                        "revoked",
                        "ok",
                    ], reads
                    result = json.loads((dest / "measurements.json").read_text())
                    assert result["network"] != os.stat("/proc/self/ns/net").st_ino
                    del result["network"]
                    events = s.events
                    result["extra_reads"] = reads.count("already spent") - 1
                    assert result["extra_reads"] >= 0
                    assert (
                        len(events)
                        == result["browser_posts"]
                        + result["benchmark_posts"]
                        + result["extra_reads"]
                    ), reads
                    for i in range(0, result["benchmark_posts"], 2):
                        assert events[i]["mode"] == result["order"][i // 2]
                        assert events[i]["channel"] == events[i + 1]["channel"]
                        assert not i or events[i]["channel"] != events[i - 1]["channel"]
                    result.update(
                        events=events,
                        tls=ssl.OPENSSL_VERSION,
                        html_bytes=len(s.page),
                    )
                    (dest / "results.json").write_text(
                        json.dumps(result, indent=2) + "\n"
                    )
                    print("done", flush=True)
                    return
                else:
                    raise ValueError(op)
            print("ok", flush=True)
        raise EOFError("client disconnected before verification")


if __name__ == "__main__":
    assert (
        __debug__
        and os.getuid()
        and {n for _, n in socket.if_nameindex()} == {"lo", "host0"}
    )
    assert (
        int(Path("/proc/self/status").read_text().split("CapEff:")[1].split()[0], 16)
        == 0
    )
    with workspace(Path(sys.argv[1]), Path.cwd(), 5) as trial:
        run(trial, Path(sys.argv[2]))
