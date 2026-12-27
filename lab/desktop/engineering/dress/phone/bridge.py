"""Loopback-only phone lab. The remote PTYs run line collectors, never user commands."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
from threading import Event, Lock, Thread

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from runtime.run import Stream, lab, trial
from specialization.roam import wire

# exec replaces bash before any phone request can be served. Count the actual
# input lines independently of both the browser and the keeper's write reply.
SINK = '''import sys
print("\\033[2J\\033[HReady · pane " + sys.argv[1])
with open(sys.argv[1], "ab", buffering=0) as log:
    for n, line in enumerate(sys.stdin.buffer, 1):
        log.write(line)
        print("Recorded", n, "·", line.decode().rstrip("\\n"))
'''


def identity(screen):
    return screen.epoch, screen.shell, screen.cols, screen.rows, screen.size


class Pane:
    def __init__(self, rig, index):
        self.rig, self.index = rig, index
        self.log = rig.project / str(index)
        self.desktop = Stream(rig, index)
        self.desktop.expect('lab $')
        self.desktop.grant()
        self.desktop.key(f'exec python3 -I -u sink.py {index}\r')
        self.original = self.desktop.expect(f'Ready · pane {index}')
        self.writer = None
        self.stale = False
        self.submitted = False
        self.denials = 0

    def read(self):
        reader = Stream(self.rig, self.index, observer=True)
        try:
            assert reader.ask('key 0 1 0d') == reader.ask('resize 0 36 12') == 'observer'
            self.denials += 2
            snap = reader.get()
            assert identity(snap) == identity(self.original)
            return {'state': 'joined' if self.submitted else 'reader',
                    'screen': snap.text.strip(), 'grid': [snap.cols, snap.rows]}
        finally:
            reader.close()

    def receive(self, msg):
        if msg['op'] == 'read':
            return self.read()
        if self.submitted:
            return {'state': 'unknown'}
        if msg['op'] == 'take':
            if self.writer is None:
                self.writer = Stream(self.rig, self.index)
            return {'state': 'writer', 'grant': self.writer.grant()}
        if self.writer is None or msg['grant'] != self.writer.grants['writer']:
            return {'state': 'stale'}
        payload = msg['text'].encode() + b'\r'
        answer = self.writer.ask(f"key {msg['grant']} 1 {payload.hex()}")
        if not self.stale:
            assert answer == 'stale'
            assert self.log.read_bytes() == b''
            self.stale = True
            return {'state': answer}
        assert answer == f'written {len(payload)}'
        self.desktop.expect('Recorded 1 ·')
        assert self.log.read_bytes() == payload[:-1] + b'\n'
        self.writer.close()
        self.submitted = True
        # Close the TCP stream without sending a response AFTER the effect.
        return None


def exchange(link, pane, body, interrupt):
    # The browser talks HTTP to a local adapter. Each action opens a fresh
    # delayed TCP connection between the adapter and the keeper-side proxy.
    revoked = Event()

    def remote(rx, send):
        message = json.loads(rx.readline())
        if interrupt:
            assert revoked.wait(3)
        result = pane.receive(message)
        if result is not None:
            send(json.dumps(result).encode() + b'\n')

    with wire.connect(link, remote) as (send, rx):
        send(body + b'\n')
        if interrupt:
            pane.desktop.grant()  # Supersede the phone after its bytes left.
            revoked.set()
        return rx.readline()


def valid(msg):
    if not isinstance(msg, dict) or type(msg.get('pane')) is not int or msg['pane'] not in (0, 1):
        return False
    if msg.get('op') in ('read', 'take'):
        return True
    text = msg.get('text')
    return (msg.get('op') == 'send' and type(msg.get('grant')) is int
            and isinstance(text, str) and text.isprintable() and bool(text.strip())
            and len(text.encode()) <= 96)


def handler(panes, link):
    lock = Lock()

    class Phone(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, body, mime):
            self.send_response(200)
            self.send_header('Content-Type', mime + '; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Security-Policy', "default-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            files = {'/': ('index.html', 'text/html'), '/phone.css': ('phone.css', 'text/css'),
                     '/phone.js': ('phone.js', 'text/javascript')}
            if self.path not in files:
                return self.send_error(404)
            path, mime = files[self.path]
            self.reply((HERE / path).read_bytes(), mime)

        def do_POST(self):
            host = '127.0.0.1:' + str(self.server.server_port)
            if (self.headers.get('Host') != host or self.headers.get('Origin') != 'http://' + host
                    or self.path != '/action' or self.headers.get('Content-Type') != 'application/json'):
                return self.send_error(403)
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 1024:
                    return self.send_error(413)
                msg = json.loads(self.rfile.read(length))
            except ValueError:
                return self.send_error(400)
            if not valid(msg):
                return self.send_error(400)
            pane = panes[msg['pane']]
            with lock:
                interrupt = msg['op'] == 'send' and not pane.stale
                answer = exchange(link, pane, json.dumps(msg).encode(), interrupt)
            if answer:
                self.reply(answer, 'application/json')
            # EOF reaches fetch too; do not synthesize an HTTP error or receipt.

    return Phone


@contextmanager
def serve(port=0):
    with lab('keeper') as rig, wire.namespace() as link:
        (rig.project / 'sink.py').write_text(SINK)
        panes = [Pane(rig, i) for i in range(2)]
        with ThreadingHTTPServer(('127.0.0.1', port), handler(panes, link)) as server:
            worker = Thread(target=server.serve_forever, args=(0.05,))
            worker.start()
            try:
                yield f'http://127.0.0.1:{server.server_port}', panes
            finally:
                server.shutdown()
                worker.join()


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    trial.BIN = Path(sys.argv[1]).resolve(strict=True)
    with serve(int(sys.argv[2])) as (origin, _):
        print('Single-use, synthetic drafts only. Open', origin, '· Ctrl+C to stop.', flush=True)
        try:
            Event().wait()
        except KeyboardInterrupt:
            pass
