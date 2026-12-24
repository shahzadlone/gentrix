"""Private local browser fixture. Launch via run.sh, not on a desktop session."""
from base64 import b64encode
from contextlib import contextmanager
from hashlib import sha256
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from queue import Queue
import signal
import subprocess
import sys
from threading import Thread
import time

from PIL import Image
from Xlib import X, XK, display
from Xlib.ext import xtest

HERE = Path(__file__).resolve().parent
TEMPLATE = (HERE / 'demo.html').read_text()
SCRIPT_HASH = b64encode(sha256(TEMPLATE.split('<script>')[1].split('</script>')[0].encode()).digest()).decode()
USERS = ['Mint', 'Indigo']
BODY = bytes(range(256)) * 16


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, data, mime, cookies=(), **headers):
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        for cookie in cookies:
            self.send_header('Set-Cookie', cookie)
        for key, value in headers.items():
            self.send_header(key.replace('_', '-'), value)
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.path != '/signin':
            return self.send_error(404)
        user = next(self.server.users)
        flags = 'HttpOnly; SameSite=Strict; Path=/'
        self.reply(user.encode(), 'text/plain', cookies=[
            f'demo={user}; {flags}', f'remember={user}; Max-Age=3600; {flags}',
            f'lax={user}; Max-Age=3600; HttpOnly; SameSite=Lax; Path=/'])

    def do_GET(self):
        cookies = SimpleCookie(self.headers.get('Cookie', ''))

        def identity(name):
            cookie = cookies.get(name)
            return cookie.value if cookie and cookie.value in USERS else 'Guest'

        user = identity('demo')
        if self.path == '/':
            doc = str(next(self.server.docs))
            page = TEMPLATE.replace('@doc@', doc).replace('@user@', user).replace('@remembered@', identity('remember'))
            self.reply(page.replace('@lax@', identity('lax')).encode(), 'text/html; charset=utf-8',
                       Content_Security_Policy=f"default-src 'self'; script-src 'sha256-{SCRIPT_HASH}'; style-src 'unsafe-inline'")
        elif self.path == '/status':
            self.reply(json.dumps([user, identity('remember'), identity('lax')]).encode(), 'application/json')
        elif self.path == '/download' and user != 'Guest':
            self.reply(user.encode() + b'\n' + BODY, 'application/octet-stream',
                       Content_Disposition='attachment; filename="sample.bin"')
        elif self.path == '/favicon.ico':
            self.reply(b'', 'image/x-icon')
        else:
            self.send_error(404)


@contextmanager
def virtual_display():
    # Only connect if our own X server successfully claimed this display.
    read, write = os.pipe()
    screen = ':179' if sys.argv[2:] == ['gpui'] else ':189'
    server = subprocess.Popen([os.getenv('XVFB', 'Xvfb'), screen, '-screen', '0', '1100x680x24',
                               '-nolisten', 'tcp', '-auth', os.environ['XAUTHORITY'], '-noreset',
                               '-displayfd', str(write)], pass_fds=[write])
    os.close(write)
    try:
        assert os.read(read, 16) == (screen[1:] + '\n').encode(), 'private Xvfb did not start'
        d = display.Display(screen)
        try:
            yield d
        finally:
            d.close()
    finally:
        os.close(read)
        server.terminate()
        server.wait()


class Input:
    def __init__(self, d):
        self.d = d
        self.root = d.screen().root

    def capture(self, path):
        pixels = self.root.get_image(0, 0, 1100, 680, X.ZPixmap, 0xffffffff)
        Image.frombytes('RGB', (1100, 680), pixels.data, 'raw', 'BGRX').save(path)

    def focus(self, previous=None):
        def window():
            for win in reversed(self.root.query_tree().children):
                if win != previous and win.get_attributes().map_state == X.IsViewable and win.get_geometry().width >= 500:
                    return win
        win = until(window)
        win.set_input_focus(X.RevertToParent, X.CurrentTime)
        self.d.sync()
        return win

    def click(self, x, y):
        xtest.fake_input(self.d, X.MotionNotify, x=x, y=y)
        for action in (X.ButtonPress, X.ButtonRelease):
            xtest.fake_input(self.d, action, 1)
        self.d.sync()

    def key(self, key):
        code = self.d.keysym_to_keycode(ord(key) if len(key) == 1 else XK.string_to_keysym(key))
        assert code, key
        for action in (X.KeyPress, X.KeyRelease):
            xtest.fake_input(self.d, action, code)
        self.d.sync()

    def type(self, text):
        for char in text:
            self.key(char)


def until(check):
    end = time.monotonic() + 5
    while not (result := check()):
        if time.monotonic() > end:
            raise TimeoutError('condition not met')
        time.sleep(.05)
    return result


# The grant is deliberately scoped to the current top-level document, in a
# separate script world. The action only calls this fixture's append control.
SCRIPT = '''(() => {
    const $ = id => document.getElementById(id);
    const cmd = COMMAND;
    const here = location.href === URL;
    if (cmd === 'grant' && here) globalThis.approved = document;
    if (cmd === 'revoke') delete globalThis.approved;
    const allowed = here && globalThis.approved === document;
    if (cmd === 'apply' && allowed) $('apply').click();
    const {doc, user, trusted, remembered, lax, subrequest} = document.body.dataset;
    return JSON.stringify({doc, user, trusted, remembered, lax, subrequest:subrequest && JSON.parse(subrequest),
        storage:localStorage.demo || null,
        draft:$('draft').value, edits:$('actions').textContent, allowed,
        focus:document.activeElement.id, title:document.title});
})()'''


class Trial:
    def __init__(self, name, url, app, d, out):
        self.name = name
        self.out = out
        self.input = Input(d)
        self.app = app
        self.script = SCRIPT.replace('URL', json.dumps(url))
        self.queue = Queue()
        self.pending = []
        Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.app.stdout:
            self.queue.put(json.loads(line))
        self.queue.put(['exit'])

    def send(self, cmd, i=0, data=''):
        print(json.dumps([cmd, i, data]), file=self.app.stdin, flush=True)

    def event(self, *prefix):
        while True:
            for index, message in enumerate(self.pending):
                if message[:len(prefix)] == list(prefix):
                    return self.pending.pop(index)
            message = self.queue.get(timeout=8)
            if message == ['exit']:
                raise RuntimeError(f'{self.name} exited; expected {prefix}, pending {self.pending}')
            self.pending.append(message)

    def state(self, i=0, cmd='read'):
        self.send('eval', i, self.script.replace('COMMAND', json.dumps(cmd)))
        return json.loads(self.event('value', i)[2])

    def expect(self, i, **expected):
        def match():
            state = self.state(i)
            return state if state.get('subrequest') and expected.items() <= state.items() else None
        try:
            return until(match)
        except TimeoutError:
            raise AssertionError((self.name, i, expected, self.state(i))) from None

    def reload(self, i):
        self.send('reload', i)
        self.event('load', i)
        return self.expect(i)

    def lose_renderer(self):
        if self.name == 'qt':
            # Qt exposes the PID, not a termination method. Only signal the
            # renderer in this new process session; pin it before checking.
            self.send('renderer')
            pid = self.event('renderer', 0)[2]
            assert pid > 1 and pid != self.app.pid
            fd = os.pidfd_open(pid)
            try:
                assert os.getsid(pid) == self.app.pid, 'not a private Qt renderer'
                signal.pidfd_send_signal(fd, signal.SIGKILL)
            finally:
                os.close(fd)
        else:
            self.send('lose')
        return self.event('lost', 0)[2:]

    def inspect(self, win, draft):
        self.send('inspect')
        frontend = self.input.focus(win)
        # Normal inspector UI, not CDP. Wait for its lazily loaded frontend.
        time.sleep(1.7)
        geom = frontend.get_geometry()
        if self.name == 'gtk':
            self.input.click(100, 667)  # Web Inspector's console prompt
        else:
            self.input.click(geom.x + 170, geom.y + 13)  # Chromium Console tab
        time.sleep(.4)
        expression = 'document.title=draft.value;'
        self.input.type(expression)
        time.sleep(.15)
        self.input.key('Return')
        title = self.expect(0, title=draft)['title']
        peer = self.expect(1, title='Local review')['title']
        time.sleep(.2)
        self.input.capture(self.out / f'{self.name}-console.png')
        return {'typed': expression, 'titles': [title, peer]}

    def run(self, root):
        record = {'version': self.event('version')[1]}
        for i in (0, 1):
            self.event('load', i)
            self.expect(i, user='Guest', storage=None)
        ui = self.input
        win = ui.focus()
        sessions = record['sessions'] = []
        for i, user in enumerate(USERS):
            ui.click(105 + 550 * i, 239)
            accepted = self.expect(i, user=user, storage=user, trusted='yes')
            if i == 0:
                record['peerAfterFirstLogin'] = self.expect(1, user='Guest', storage=None)
            sessions.append({'clicked': accepted})
        for i, session in enumerate(sessions):
            loaded = self.reload(i)
            assert loaded['doc'] != session['clicked']['doc']
            assert loaded['user'] == loaded['remembered'] == loaded['lax'] == loaded['storage'] == USERS[i], loaded
            assert loaded['subrequest'] == [USERS[i]] * 3, loaded
            session['reloaded'] = loaded
            ui.click(260 + 550 * i, 239)
            status = self.event('file', i)[2]
            actual = (root / f'{i}.bin').read_bytes()
            assert status == 'completed' and actual == USERS[i].encode() + b'\n' + bytes(range(256)) * 16
            session['file'] = {'status': status, 'bytes': len(actual), 'sha256': sha256(actual).hexdigest()}
        for i, text in [(1, 'peer'), (0, 'human')]:
            ui.click(113 + 550 * i, 363)
            self.expect(i, focus='draft')
            ui.type(text)
            self.expect(i, draft=text, focus='draft')
        trace = record['actions'] = {}

        def action(label, i, allowed, text):
            state = self.state(i, 'apply')
            assert state['allowed'] == allowed and state['draft'] == text, state
            trace[label] = state
            return state

        before = action('noGrant', 0, False, 'human')
        assert self.state(0, 'grant')['allowed']
        action('otherPane', 1, False, 'peer')
        approved = action('granted', 0, True, 'human [reviewed]')
        assert before['doc'] == approved['doc'] and approved['edits'] == '1 edit'
        self.state(0, 'revoke')
        action('revoked', 0, False, 'human [reviewed]')
        ui.key('End')
        ui.type(' back')
        trace['takeover'] = self.expect(0, draft='human [reviewed] back', edits='1 edit', focus='draft')
        self.expect(1, draft='peer', edits='0 edits')
        time.sleep(.2)
        ui.capture(self.out / f'{self.name}-draft.png')
        assert self.state(0, 'grant')['allowed']
        navigated = self.reload(0)
        assert navigated['doc'] != before['doc']
        assert navigated['user'] == navigated['remembered'] == navigated['lax'] == navigated['storage'] == USERS[0], navigated
        action('freshDocumentSameURL', 0, False, '')

        assert self.state(0, 'grant')['allowed']
        ui.click(113, 363)
        self.expect(0, focus='draft')
        ui.type('unsaved')
        loss = record['loss'] = {'before': self.expect(0, draft='unsaved')}
        loss['event'] = self.lose_renderer()
        loss['peerBeforeRecovery'] = self.expect(1, draft='peer', user='Indigo')
        restored = loss['reloaded'] = self.reload(0)
        assert restored['doc'] != navigated['doc']
        action('afterLoss', 0, False, restored['draft'])
        # Compare the first request after process replacement to an ordinary
        # subsequent same-site reload; record both regardless of identity.
        loss['secondReload'] = self.reload(0)
        loss['peerAfterRecovery'] = self.expect(1, draft='peer', user='Indigo')
        ui.click(113, 363)
        text = self.expect(0, focus='draft')['draft'] + 'consoleproof'
        ui.key('End')
        ui.type('consoleproof')
        self.expect(0, draft=text)
        record['inspector'] = self.inspect(win, text)
        return record


def main():
    out = Path(sys.argv[1])
    home = Path.home()
    commands = {
        'electron': [os.getenv('ELECTRON', 'electron44'), '--ozone-platform=x11', HERE / 'electron.cjs'],
        'gtk': [os.getenv('GTK_PYTHON', 'python3'), HERE / 'gtk.py'],
        'qt': [home / 'qt'],
        'gpui': [sys.executable, HERE.parent / 'next/history/host.py'],
    }
    data = {}
    with virtual_display() as d, ThreadingHTTPServer(('127.0.0.1', 0), Fixture) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        url = f'http://127.0.0.1:{server.server_port}/'
        for name in sys.argv[2:]:
            print(name, flush=True)
            server.users = iter(USERS)
            server.docs = iter(range(1, 100))
            root = home / f'{name}-profiles'
            root.mkdir()
            with subprocess.Popen([*commands[name], root, url], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  text=True, start_new_session=True) as app:
                trial = Trial(name, url, app, d, out)
                try:
                    data[name] = trial.run(root)
                    trial.send('quit')
                    assert app.wait(5) == 0
                except BaseException:
                    trial.input.capture(out / f'{name}-error.png')
                    app.terminate()
                    raise
        server.shutdown()
    (out / 'results.json').write_text(json.dumps(data, separators=(',', ':')) + '\n')


if __name__ == '__main__':
    if not __debug__:
        sys.exit('This probe requires Python assertions.')
    main()
