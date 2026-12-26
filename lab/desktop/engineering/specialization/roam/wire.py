"""Keep both ends of each TCP connection in a loopback-only namespace, not the GUIs."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
import socket
import subprocess as sp
import sys

DELAY = 130
JITTER = 20


def serve(fd, outer):
    if os.readlink('/proc/self/ns/net') == outer or socket.if_nameindex() != [(1, 'lo')]:
        raise RuntimeError('refusing to configure a non-private link')
    sp.run(['ip', 'link', 'set', 'lo', 'up'], check=True)
    sp.run(['tc', 'qdisc', 'add', 'dev', 'lo', 'root', 'netem', 'delay',
            f'{DELAY}ms', f'{JITTER}ms'], check=True)
    with socket.socket(fileno=fd) as pipe, socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        listener.settimeout(6)
        while pipe.recv(1) == b'+':
            with socket.create_connection(listener.getsockname(), timeout=6) as client:
                server, _ = listener.accept()
                with server:
                    socket.send_fds(pipe, [b'+'], [client.fileno(), server.fileno()])


@contextmanager
def namespace():
    parent, child = socket.socketpair()
    with parent, child, sp.Popen([
        'unshare', '--user', '--map-root-user', '--net', sys.executable, '-B', __file__,
        str(child.fileno()), os.readlink('/proc/self/ns/net'),
    ], pass_fds=[child.fileno()]) as proc:
        child.close()
        parent.settimeout(8)
        try:
            yield parent
        finally:
            parent.close()
            if proc.wait(timeout=8):
                raise RuntimeError('private link failed')


@contextmanager
def connect(pipe, handler):
    pipe.sendall(b'+')
    token, fds, _, _ = socket.recv_fds(pipe, 1, 2)
    if token != b'+' or len(fds) != 2:
        raise RuntimeError('missing private TCP endpoints')
    with socket.socket(fileno=fds[0]) as client, socket.socket(fileno=fds[1]) as server:
        for end in (client, server):
            end.settimeout(8)
            end.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

        def run():
            try:
                with server.makefile('rb') as requests:
                    handler(requests, server.sendall)
            finally:
                server.shutdown(socket.SHUT_WR)

        with client.makefile('rb') as replies, ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(run)
            try:
                yield client.sendall, replies
            finally:
                client.shutdown(socket.SHUT_WR)
                task.result(timeout=9)


if __name__ == '__main__':
    serve(int(sys.argv[1]), sys.argv[2])
