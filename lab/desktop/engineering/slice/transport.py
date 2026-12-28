"""One private desktop socket and one enrolled TLS client. No cross-channel fallback."""

from contextlib import contextmanager
import json
from pathlib import Path
from socketserver import StreamRequestHandler, UnixStreamServer
from threading import Thread

from frontier.phone.host import Reader, gateway


class DesktopConnection(StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(5)
        packet = self.rfile.readline(1025)
        if not packet.endswith(b"\n") or len(packet) > 1024:
            return
        try:
            msg = json.loads(packet)
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        state = self.server.workspace.request("desktop", msg)
        if state is not None:
            try:
                self.wfile.write(json.dumps(state).encode() + b"\n")
            except BrokenPipeError:
                # A closed Qt window is not a cancellation or a reason to replay.
                pass


class Handset(Reader):
    def do_POST(self):
        s = self.server
        length = self.headers.get("Content-Length", "")
        if (
            self.path != "/api"
            or self.headers.get("Origin") != "https://" + s.authority
            or self.headers.get("Host") != s.authority
            or self.headers.get_content_type() != "application/json"
            or "Transfer-Encoding" in self.headers
            or not length.isdecimal()
            or len(length) > 4
            or not 0 < int(length) <= 1024
        ):
            return self.send_error(403)
        try:
            msg = json.loads(self.rfile.read(int(length)))
            fields = {
                "state": set(),
                "lookup": {"question"},
                "decide": {"choice", "fingerprint", "question"},
            }[msg["op"]]
            if msg.keys() - {"op"} != fields or not all(
                isinstance(v, str) for v in msg.values()
            ):
                raise ValueError()
        except (ValueError, KeyError, TypeError):
            return self.send_error(400)
        with s.guard:
            if self.device not in s.enrolled:
                return self.send_error(403)
            state = s.workspace.request("phone", msg)
            s.events.append(
                dict(
                    op=msg["op"],
                    fetch=self.headers["X-Fetch-Id"],
                    channel=self.channel,
                    question=msg.get("question"),
                    tls=self.connection.version(),
                    result=state["result"] if state else "lost",
                )
            )
        if state is None:
            self.close_connection = True
            return
        assert not {"shell", "terminal", "history"}.intersection(state)
        self.reply("application/json", json.dumps(state).encode())


@contextmanager
def clients(workspace):
    path = workspace.root / "qt.sock"
    with (
        UnixStreamServer(str(path), DesktopConnection) as local,
        gateway(
            workspace,
            "127.0.0.1",
            workspace.root,
            ("phone",),
            "nodelay",
            handler=Handset,
        ) as (server, ids),
    ):
        server.workspace = local.workspace = workspace
        server.page = Path(__file__).with_name("phone.html").read_bytes()
        thread = Thread(target=local.serve_forever, daemon=True)
        thread.start()
        try:
            yield path, server, ids["phone"]
        finally:
            local.shutdown()
            thread.join()
            path.unlink()
