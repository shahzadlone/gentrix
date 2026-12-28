"""Run from the checkout: python -B trial.py BINARIES PRIVATE_SCRATCH DESTINATION."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.metadata import version
import json
import multiprocessing as mp
import os
from pathlib import Path
import platform
from select import select
import socket
import sys
from time import monotonic, sleep

WORKBENCH = Path(__file__).resolve().parents[4] / 'workbench'
sys.path.insert(0, str(WORKBENCH))
from journey import workspace

ONE_WAY_MS = 35
DEADLINE_MS = 700
REQUEST_CAP = 1024
REPLY_CAP = 4096
FIELDS = {'list': set(), 'selected': {'revision', 'pane'}, 'read': {'revision', 'pane', 'pin'}}


def reader(*, response_check='', deadline_ms=DEADLINE_MS):
    # Install a same-origin transport, keeping the reader's markup and state machine intact.
    source = (WORKBENCH / 'reader.html').read_text()
    assert source.count('default-src') == source.count('<script>') == 1
    transport = '''<script>
async function inspectPane(op, args) {
  const start = performance.now();
  try {
    const reply = await fetch('/inspect', {
      method: 'POST', mode: 'same-origin', credentials: 'omit', redirect: 'error',
      cache: 'no-store', headers: {'Content-Type': 'application/json'},
      signal: AbortSignal.timeout(DEADLINE_MS), body: JSON.stringify({op, ...args})
    });
    RESPONSE_CHECK
    if (!reply.ok) throw Error();
    return await reply.json();
  } catch (e) {
    if (e.name === 'NotAllowedError') throw e;
    const reason = e.name === 'TimeoutError' ? 'Timed out.' : 'Connection interrupted.';
    throw Error(reason + ' Refresh to check. RETRY_NOTICE');
  } finally {
    performance.measure(op, {start});
  }
}
</script>'''.replace('DEADLINE_MS', str(deadline_ms))
    notice = 'Delivery unknown.' if response_check else 'Nothing was retried.'
    transport = transport.replace('RESPONSE_CHECK', response_check).replace('RETRY_NOTICE', notice)
    return source.replace('default-src', "connect-src 'self'; default-src").replace(
        '<script>', transport + '<script>'
    ).encode()


def receive(pipe):
    if not pipe.poll(5):
        raise TimeoutError('fixture control pipe')
    return pipe.recv()


class Handler(BaseHTTPRequestHandler):
    # HTTP/1.0, one request per connection. No file serving or request logs.
    def log_message(self, *args):
        pass

    def reply(self, mime, body):
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != '/' or self.headers.get('Host') != self.server.authority:
            return self.send_error(404)
        self.reply('text/html; charset=utf-8', self.server.page)

    def do_POST(self):
        if (self.path != '/inspect' or self.headers.get('Host') != self.server.authority
                or self.headers.get('Origin') != 'http://' + self.server.authority
                or self.headers.get('Content-Type') != 'application/json'):
            return self.send_error(403)
        length = self.headers.get('Content-Length', '')
        if not length.isdecimal() or len(length) > 4 or not 0 < int(length) <= REQUEST_CAP:
            return self.send_error(413)
        body = self.rfile.read(int(length))
        try:
            message = json.loads(body)
        except ValueError:
            return self.send_error(400)
        op = message.get('op') if isinstance(message, dict) else None
        if not isinstance(op, str) or op not in FIELDS or message.keys() - {'op'} != FIELDS[op]:
            return self.send_error(400)

        fault = self.server.fault
        self.server.fault = None
        sleep(ONE_WAY_MS / 1000)
        if fault == 'hold':
            self.server.pipe.send(('held', op))
            assert receive(self.server.pipe) == 'release'
        if fault == 'stall':
            # Hold the connection open until Chromium cancels the request.
            assert self.connection.recv(1) == b''
            self.server.log.append(dict(op=op, sent=len(body), received=0, outcome='cancelled'))
            return

        start = monotonic()
        with socket.socket(socket.AF_UNIX) as peer:
            peer.settimeout(1)
            peer.connect(str(self.server.inspector))
            peer.sendall(body + b'\n')
            with peer.makefile('rb') as stream:
                packet = stream.readline(REPLY_CAP + 1)
        inspect_ms = round(1000 * (monotonic() - start), 2)
        if not packet.endswith(b'\n'):
            return self.send_error(502)
        answer = json.loads(packet)
        size = len(packet) - 1
        event = dict(op=op, sent=len(body), received=size, inspect_ms=inspect_ms,
                     outcome=answer.get('error', 'ok'))
        if op == 'selected':
            event.update(row=answer['row'] + 1, shared=answer['shared'])
        if op == 'read' and 'row' in answer:
            event['trail'] = answer['row'][0]
        sleep(ONE_WAY_MS / 1000)
        if fault == 'drop':
            # Rust has already returned a row. End the TCP stream before ANY HTTP response.
            event.update(outcome='discarded', discarded=size, received=0)
            self.connection.shutdown(socket.SHUT_RDWR)
        else:
            self.reply('application/json', packet[:-1])
        self.server.log.append(event)


def serve(inspector, pipe):
    with HTTPServer(('127.0.0.1', 0), Handler) as server:
        server.inspector = inspector
        server.pipe = pipe
        server.authority = f'127.0.0.1:{server.server_port}'
        server.page = reader()
        server.log = []
        server.fault = None
        pipe.send('http://' + server.authority + '/')
        while True:
            ready, _, _ = select([server, pipe], [], [])
            if server in ready:
                conn, address = server.get_request()
                conn.settimeout(3)
                server.process_request(conn, address)
            if pipe in ready:
                command = pipe.recv()
                if command == 'finish':
                    pipe.send(server.log)
                    return
                assert not server.fault and command in ('hold', 'drop', 'stall')
                server.fault = command
                pipe.send('armed')


@contextmanager
def gateway(inspector):
    ctx = mp.get_context('spawn')  # no inherited workspace or keeper connections
    controller, remote = ctx.Pipe()
    child = ctx.Process(target=serve, args=(inspector, remote))
    child.start()
    remote.close()
    try:
        yield controller, receive(controller)
    finally:
        controller.close()
        child.join(2)
        if child.is_alive():
            child.terminate()
            child.join()
    assert child.exitcode == 0


def run(t, dest):
    from playwright.sync_api import sync_playwright, expect

    host = t.start()
    files = host.act('launch', host='home', tool='files')['panes'][1]
    pane = host.act('open', pane=files['id'], pin=files['pin'])['panes'][2]['id']

    def approve(index):
        selected = host.act('select', pane=pane, row=index)['panes'][2]
        host.act('share', pane=pane, pin=selected['pin'])

    with gateway(t.root / 'inspect') as (control, url), sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, chromium_sandbox=True)
        page = browser.new_page(viewport={'width': 390, 'height': 760}, has_touch=True, is_mobile=True)
        page.set_default_timeout(3000)
        requests = []
        page.on('request', lambda req: requests.append(req.post_data_json['op']) if req.method == 'POST' else None)
        status = page.get_by_role('status')
        action = page.locator('#action')
        cells = page.locator('dd')

        def arm(fault):
            control.send(fault)
            assert receive(control) == 'armed'

        def check(text, shot=None):
            expect(status).to_contain_text(text)
            expect(cells).to_have_count(0)
            expect(action).to_have_text('Refresh')
            if shot:
                page.screenshot(path=dest / (shot + '.png'))

        def offer(row):
            action.tap()
            expect(action).to_have_text('Read row')
            expect(page.locator('#target')).to_contain_text(f'ROW {row} ')
            expect(cells).to_have_count(0)

        page.goto(url)
        check('Choose Share once')
        approve(1)
        offer(2)
        arm('hold')
        action.tap()
        assert receive(control) == ('held', 'read')
        approve(2)  # change both selection and approval while the old tap is in flight
        control.send('release')
        check('Selection expired', 'expired')
        offer(3)
        arm('drop')
        action.tap()
        check('Connection interrupted', 'lost')
        page.wait_for_timeout(2 * DEADLINE_MS)  # observe idle requests for two deadline windows
        assert requests.count('read') == 2
        action.tap()
        check('Choose Share once', 'rejoined')
        expect(page.locator('#target')).to_contain_text('ROW 3 ')
        approve(3)
        offer(4)
        action.tap()
        expect(cells).to_have_text(['Tolmie Peak', 'Rainier', '9.0', 'Open'])
        expect(status).to_contain_text('one read used')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.screenshot(path=dest / 'approved.png')
        arm('stall')
        action.tap()
        check('Timed out')
        action.tap()
        check('Choose Share once')
        timings = page.evaluate("performance.getEntriesByType('measure').map(e=>[e.name,e.duration])")
        control.send('finish')
        events = receive(control)
        browser.close()

    pair = ['list', 'selected']
    assert requests == pair * 2 + ['read'] + pair + ['read'] + pair * 2 + ['read', 'list'] + pair
    assert requests == [e['op'] for e in events] == [op for op, ms in timings]
    for event, (_, elapsed) in zip(events, timings):
        event['client_ms'] = round(elapsed, 2)
    stale, lost, delivered = [e for e in events if e['op'] == 'read']
    assert stale['outcome'].startswith('stale workspace revision') and 'trail' not in stale
    assert lost['trail'] == 'Cascade Pass' and lost['outcome'] == 'discarded' and lost['received'] == 0
    assert delivered['trail'] == 'Tolmie Peak' and delivered['outcome'] == 'ok'
    assert [(e['row'], e['shared']) for e in events if e['op'] == 'selected'] == [
        (1, False), (2, True), (3, True), (3, False), (4, True), (4, False)]
    assert events[-3]['outcome'] == 'cancelled' and not host.state()['writer']
    return dict(chromium=browser.version, playwright=version('playwright'), python=platform.python_version(),
                linux=platform.release(), delay_per_leg_ms=ONE_WAY_MS, deadline_ms=DEADLINE_MS,
                quiet_ms=2 * DEADLINE_MS, request_cap=REQUEST_CAP, response_cap=REPLY_CAP,
                html_bytes=len(reader()), events=events)


def main():
    if not __debug__ or os.getuid() == 0:
        raise RuntimeError('use a non-root user and enable Python assertions')
    binaries, scratch, dest = map(lambda x: Path(x).resolve(), sys.argv[1:])
    namespace = str(os.stat('/proc/self/ns/net').st_ino)
    if 'ROAM_PARENT_NET' not in os.environ:
        os.umask(0o077)
        clean = {k: os.environ[k] for k in ('PATH', 'LD_LIBRARY_PATH', 'PLAYWRIGHT_BROWSERS_PATH')}
        clean.update(HOME=str(scratch), TMPDIR=str(scratch), PYTHONDONTWRITEBYTECODE='1',
                     ROAM_PARENT_NET=namespace, LANG='C.UTF-8')
        os.execvpe('unshare', ['unshare', '-Ucn', '--keep-caps', '--', 'sh', '-ec',
                   'ip link set lo up; exec setpriv --ambient-caps=-all --inh-caps=-all "$@"',
                   'roam', sys.executable, *sys.argv], clean)
    assert namespace != os.environ['ROAM_PARENT_NET'] and socket.if_nameindex() == [(1, 'lo')]
    dest.mkdir(parents=True, exist_ok=True)
    with workspace(binaries, scratch, 5) as trial:
        result = run(trial, dest)
    (dest / 'results.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
