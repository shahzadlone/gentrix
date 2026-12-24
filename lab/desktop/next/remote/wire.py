"""One read-only TCP provider. Only an inherited control socket can open a grant."""

import hashlib
import json
import os
import socket
import subprocess
import sys
from contextlib import contextmanager

from snapshot import COUNT, WIDTH

ROWS = 12
BLOCK = 1 << 20
SIZE = WIDTH * COUNT
HEADER = 512


def encode(**fields):
    line = json.dumps(fields, separators=(",", ":")).encode() + b"\n"
    assert len(line) <= HEADER
    return line


def serve(sock, fd, revision, grant, fault, allowance):
    size = os.fstat(fd).st_size
    pending = {}

    def reply(status, payload=b"", **fields):
        header = encode(status=status, size=len(payload), **fields)
        sock.sendall(header)
        if payload:
            sock.sendall(payload)

    def page(seq, start):
        rows = os.pread(fd, WIDTH * ROWS, WIDTH * start)
        reply("page", rows, seq=seq, start=start, revision=revision)

    with sock.makefile("rb") as stream:
        while line := stream.readline(HEADER):
            assert line.endswith(b"\n")
            command = json.loads(line)
            op = command["op"]
            if command["revision"] != revision:
                reply("changed")
            elif op == "ping":
                reply("pong")
            elif op == "page":
                seq, start = command["seq"], command["start"]
                if not 0 <= start <= COUNT - ROWS:
                    reply("range")
                elif fault == "disconnect":
                    return
                elif not command["defer"]:
                    page(seq, start)
                elif len(pending) >= 3:
                    reply("busy")
                else:
                    pending[seq] = start
            elif op == "cancel" and command["seq"] in pending:
                del pending[command["seq"]]
                reply("cancelled", seq=command["seq"])
            elif op == "flush":
                # Force the newer request to complete first, not TCP packet reordering.
                while pending:
                    page(*pending.popitem())
                reply("drained")
            elif op == "export" and grant == "export":
                offset, length = command["offset"], command["length"]
                if not 0 < length <= min(BLOCK, allowance):
                    reply("quota")
                    continue
                if offset < 0 or offset + length > size:
                    reply("range")
                    continue
                allowance -= length
                data = os.pread(fd, length, offset)
                digest = hashlib.sha256(data).hexdigest()
                if fault == "drop" and offset >= 2 * BLOCK:
                    sock.sendall(
                        encode(
                            status="block", size=length, offset=offset, sha256=digest
                        )
                    )
                    sock.sendall(memoryview(data)[: length // 8])
                    return
                if fault == "corrupt":
                    data = bytearray(data)
                    data[0] ^= 1
                    fault = ""
                reply("block", data, offset=offset, sha256=digest)
            else:
                reply("denied")


class Connection:
    def __init__(self, sock, reader, revision):
        self.sock, self.reader, self.revision = sock, reader, revision
        self.sent = self.received = 0

    def send(self, op, *, revision=None, **args):
        frame = encode(op=op, revision=revision or self.revision, **args)
        self.sock.sendall(frame)
        self.sent += len(frame)

    def receive(self):
        line = self.reader.readline(HEADER)
        assert line.endswith(b"\n")
        meta = json.loads(line)
        assert 0 <= meta["size"] <= BLOCK
        data = self.reader.read(meta["size"])
        self.received += len(line) + len(data)
        return meta, data

    def expect(self, status):
        meta, data = self.receive()
        assert meta["status"] == status and meta["size"] == 0 and not data, meta
        return meta


@contextmanager
def network(path, revision):
    # The presenter and X server keep their own namespace. The controller receives
    # TCP sockets created *inside* the isolated netns via SCM_RIGHTS, not a proxy.
    control, peer = socket.socketpair(type=socket.SOCK_SEQPACKET)
    with control, peer, path.open("rb") as source:
        control.settimeout(8)
        argv = [
            "unshare",
            "--user",
            "--map-root-user",
            "--net",
            sys.executable,
            "-BsE",
            __file__,
            str(peer.fileno()),
            str(source.fileno()),
            revision,
            os.readlink("/proc/self/ns/net"),
        ]
        with subprocess.Popen(
            argv,
            pass_fds=(peer.fileno(), source.fileno()),
            stdin=subprocess.DEVNULL,
            env={"PATH": "/usr/bin:/bin"},
            cwd=path.parent,
        ) as process:
            peer.close()

            @contextmanager
            def connect(grant="view", fault="", *, allowance=0):
                control.sendall(encode(grant=grant, fault=fault, allowance=allowance))
                msg, fds, _, _ = socket.recv_fds(control, 4, 1)
                assert msg == b"open" and len(fds) == 1
                with socket.socket(fileno=fds[0]) as sock:
                    sock.settimeout(5)
                    with sock.makefile("rb") as stream:
                        yield Connection(sock, stream, revision)

            try:
                yield connect
            finally:
                control.close()
                if process.wait(timeout=10):
                    raise RuntimeError("private provider failed")


def provider(control, fd, revision, outer_namespace):
    if os.readlink("/proc/self/ns/net") == outer_namespace or socket.if_nameindex() != [
        (1, "lo")
    ]:
        raise RuntimeError("expected a fresh loopback-only network namespace")
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    subprocess.run(
        ["tc", "qdisc", "add", "dev", "lo", "root", "netem", "delay", "40ms"],
        check=True,
    )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        while request := control.recv(HEADER):
            options = json.loads(request)
            with socket.create_connection(listener.getsockname(), timeout=4) as local:
                local.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                socket.send_fds(control, [b"open"], [local.fileno()])
            client, _ = listener.accept()
            with client:
                client.settimeout(8)
                client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                serve(client, fd, revision, **options)


if __name__ == "__main__":
    with socket.socket(fileno=int(sys.argv[1])) as control:
        provider(control, int(sys.argv[2]), sys.argv[3], sys.argv[4])
