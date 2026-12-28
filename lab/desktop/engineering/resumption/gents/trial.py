"""Drive the Linux window with XTEST, independently inspect the resulting Gents documents."""

from contextlib import contextmanager, ExitStack
import errno
import json
import os
from pathlib import Path
import socket
import subprocess as sp
import sys
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import urlopen

from PIL import Image
from Xlib import X, XK
from Xlib.ext import xtest

from adapter import ENDPOINT

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3] / 'workbench'))
from journey import wait_for, workspace
from window_trial import seat

BIN, GENTS, MODEL, WORK, OUT = map(Path, sys.argv[1:])
HOME, WIRE = WORK / 'node', WORK / 'wire'
ADDRESS = WIRE / 'chat'
WIDTH, HEIGHT = 1420, 900
FIRST = 'suggest a short name for a trail through maple trees'
SECOND = 'what name did you suggest for the trail'


def until(check, task, timeout=15):
    start = monotonic()
    while monotonic() - start < timeout:
        result = check()
        if result:
            return result
        sleep(.04)
    raise TimeoutError(task)


@contextmanager
def running(args, log, **kwargs):
    proc = sp.Popen(args, stdin=sp.DEVNULL, stderr=log, stdout=log, **kwargs)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=6)


def sandbox():
    return ['bwrap', '--die-with-parent', '--unshare-all', '--share-net', '--clearenv',
            '--ro-bind', '/usr', '/usr', '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib', '/lib64',
            '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--chdir', '/tmp',
            '--setenv', 'LANG', 'C.UTF-8', '--setenv', 'PATH', '/usr/bin']


def client():
    return [*sandbox(), '--setenv', 'HOME', '/home/node', '--bind', HOME, '/home/node',
            '--ro-bind', GENTS, '/gents']


class Lab:
    def __init__(self, stack):
        HOME.mkdir()
        WIRE.mkdir()
        self.log = stack.enter_context((WORK / 'node.log').open('wb'))
        init = self.query('init', '--node-name', 'ridge', '--tool-package', 'minimal', '--backend-preset', 'llama-cpp',
                          '--inference-url', 'http://127.0.0.1:8080/v1', '--model-name', 'qwen',
                          '--openai-wire-api', 'chat-completions', live=False)
        assert init['tool_ceiling'] == 'meta-only' and init['init']['api_key'] is None
        self.node, self.agent = init['node_did'], init['default_agent_did']

    def query(self, *args, live=True):
        flags = ['--graphql', ENDPOINT] if live else []
        return json.loads(sp.check_output([*client(), '/gents', *args, *flags], stderr=self.log, timeout=15))

    @contextmanager
    def start(self, source=''):
        with ExitStack() as stack:
            llama = stack.enter_context(running([
                *sandbox(), '--setenv', 'HOME', '/tmp', '--setenv', 'LD_LIBRARY_PATH', '/ll',
                '--ro-bind', WORK / 'll', '/ll', '--ro-bind', MODEL, '/q.gguf', '/ll/llama-server',
                '--model', '/q.gguf', '--alias', 'qwen', '--host', '127.0.0.1', '--port', '8080',
                '--ctx-size', '12288', '--parallel', '1', '--threads', '5', '--threads-batch', '5',
                '--seed', '2', '--temp', '0', '--predict', '128', '--no-webui'], self.log))

            def health():
                assert llama.poll() is None
                try:
                    with urlopen('http://127.0.0.1:8080/health', timeout=1) as f:
                        return json.load(f)['status'] == 'ok'
                except URLError:
                    return False

            until(health, 'llama-server')
            server = stack.enter_context(running([*client(), '/gents', 'runtime', 'server', '--p2p-transport', 'none',
                                                 '--tool-ceiling', 'meta-only', '--bash-mode', 'off',
                                                 '--store-memory', 'desktop'], self.log))

            def ready():
                assert server.poll() is None
                try:
                    status = self.query('status', '--output', 'json')
                except sp.CalledProcessError:
                    return False
                if status['runnable_agent_count']:
                    assert status['node_did'] == self.node and status['default_agent_did'] == self.agent
                    return status['readiness_status'] == 'ready'

            until(ready, 'Gents runnable')
            ADDRESS.unlink(missing_ok=True)
            adapter = stack.enter_context(running([*client(), '--bind', WIRE, '/wire',
                '--ro-bind', HERE / 'adapter.py', '/adapter.py', '/usr/bin/python3', '-IBu', '/adapter.py',
                self.node, self.agent, source], self.log))
            wait_for(ADDRESS.exists, 'adapter ready')
            yield
            assert all(p.poll() is None for p in (server, llama, adapter))

        # The bwrap supervisor can exit just before Linux reaps the service.
        def closed(port):
            with socket.socket() as stream:
                return stream.connect_ex(('127.0.0.1', port)) == errno.ECONNREFUSED

        wait_for(lambda: closed(8080) and closed(9191), 'old listeners gone')

    def sessions(self):
        return self.query('sessions', 'list', '--output', 'json')['items']

    def inspect(self, source, child):
        # Match storage references, not previews or a claim in the UI.
        def blocks(session):
            rows = self.query('utils', 'data', 'query', 'find', '--collection', 'AgentMessage',
                              '--field', 'message_key', '--field', 'role', '--field', 'blocks', '--field', 'sequence',
                              '--filter', json.dumps({'session_id': {'_eq': session}}))
            assert not rows['truncated']
            return [(m['role'], m['sequence'], m['blocks']) for m in sorted(rows['results'], key=lambda r: r['sequence'])
                    if not m['message_key'].endswith(':context')]
        original, copied = blocks(source), blocks(child)
        assert len(original) == 4 and copied == original[:2] and [m[0] for m in copied] == ['user', 'assistant']
        doc = self.query('sessions', 'show', child)
        fork = doc['provenance']['fork']
        assert fork == dict(at_user_turn=1, source_session_id=source) and doc['request_count'] == 0
        return dict(session=child, fork=fork, new_requests=doc['request_count'],
                    matching_blocks=[[role, seq, body[0]['text']['output']['close_doc_id']] for role, seq, body in copied])


@contextmanager
def connection():
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(15)
        sock.connect(str(ADDRESS))
        with sock.makefile('rb') as lines:
            def call(op, **args):
                sock.sendall(json.dumps(dict(op=op, **args)).encode() + b'\n')
                return json.loads(lines.readline())
            yield call


def snapshot():
    with connection() as call:
        return call('open')


def refused(view):
    fields = dict(session=view['session'], revision=view['revision'])
    with connection() as call:
        ticket = call('review', **fields)['ticket']
        wrong = call('allow', ticket=ticket, **(fields | dict(session='other')))['error']
    with connection() as call:
        ticket = call('review', **fields)['ticket']
        assert call('deny', ticket=ticket, **fields)['op'] == 'deny'
        replay = call('allow', ticket=ticket, **fields)['error']
    with connection() as call:
        ticket = call('review', **fields)['ticket']
    with connection() as call:
        detached = call('allow', ticket=ticket, **fields)['error']
    assert wrong == 'Session changed' and replay == detached == 'No current review'
    return dict(wrong_session=wrong, after_deny=replay, new_connection=detached)


class Window:
    def __init__(self, trial, seat_name, display):
        self.t, self.c = trial, display
        self.env = dict(os.environ, DISPLAY=seat_name, QT_QPA_PLATFORM='xcb',
                        GENTRIX_TRACE='1', TRIAL_CHAT=str(ADDRESS))
        self.log = WORK / 'window.log'

    @contextmanager
    def open(self, count, session=''):
        def locate():
            for win in self.c.screen().root.query_tree().children:
                if win.get_attributes().map_state == X.IsViewable and win.get_geometry().width > 700:
                    return win

        with self.log.open('wb') as log, running([WORK / 'chat-window', self.t.root / 'workspace'], log, env=self.env) as app:
            self.app, self.cursor = app, 0
            self.win = wait_for(locate, 'mapped Qt')
            self.win.configure(x=0, y=0, width=WIDTH, height=HEIGHT)
            self.win.set_input_focus(X.RevertToParent, X.CurrentTime)
            self.c.sync()
            self.event('layout ')
            self.keys('Alt_L', 'g')
            self.event(f'chat received open {count} {session}'.rstrip())
            yield
            app.kill()
            app.wait(timeout=3)

    def event(self, message):
        def check():
            assert self.app.poll() is None
            text = self.log.read_text()
            pos = text.find('workspace: ' + message, self.cursor)
            if pos >= 0:
                self.cursor = text.find('\n', pos) + 1
                return True
            if 'chat lost ' in text[self.cursor:]:
                raise RuntimeError(text[self.cursor:])
        until(check, message, 60 if 'send' in message else 12)

    def keys(self, *keys):
        codes = [self.c.keysym_to_keycode(XK.string_to_keysym(k)) for k in keys]
        assert all(codes)
        for code in codes:
            xtest.fake_input(self.c, X.KeyPress, code)
        for code in reversed(codes):
            xtest.fake_input(self.c, X.KeyRelease, code)
        self.c.sync()

    def send(self, message, count):
        for ch in message:
            self.keys('space' if ch == ' ' else ch)
        start = monotonic()
        self.keys('Return')
        self.event(f'chat received send {count}')
        assert message not in self.t.client.state()['panes'][0]['text']
        return round(1000 * (monotonic() - start))

    def review(self):
        self.keys('Alt_L', 'b')
        self.event('chat received review 2')

    def shot(self, name):
        sleep(.16)
        frame = self.win.get_image(0, 0, WIDTH, HEIGHT, X.ZPixmap, 0xFFFFFFFF)
        picture = Image.frombytes('RGB', (WIDTH, HEIGHT), frame.data, 'raw', 'BGRX')
        assert picture.getextrema()[1][1] > 180
        picture.save(OUT / 'images' / f'{name}.webp', lossless=True)


def exercise():
    assert __debug__ and not os.getenv('DISPLAY') and not os.getenv('WAYLAND_DISPLAY')
    with ExitStack() as stack:
        lab = Lab(stack)
        trial = stack.enter_context(workspace(BIN, WORK, 8))
        c = trial.start()
        files = c.act('launch', host='home', tool='files')['panes'][1]
        data = c.act('open', pane=files['id'], pin=files['pin'])['panes'][2]
        selected = c.act('select', pane=data['id'], row=1)['panes'][2]
        win = Window(trial, *stack.enter_context(seat(WORK)))
        with lab.start():
            assert not lab.sessions()
            with win.open(0):
                first = win.send(FIRST, 1)
                win.shot('first')
            original, = lab.sessions()
            source = original['session_id']
            one = snapshot()['turns']
            assert one[0]['prompt'] == FIRST and len(one) == 1
            print('first', one)

        # No model cache or adapter memory survives. Supply the exact source, never "latest".
        with lab.start(source):
            assert snapshot()['turns'] == one
            with win.open(1, source):
                second = win.send(SECOND, 2)
                win.review()
                win.shot('review')
                win.keys('space')  # Deny is initially focused.
                win.event('chat received deny 2')
                win.shot('denied')
                assert len(lab.sessions()) == 1
                win.review()  # Kill Qt with an unanswered review.
            view = snapshot()
            assert view['turns'][:1] == one and view['turns'][1]['prompt'] == SECOND and len(view['turns']) == 2
            blocked = refused(view)
            assert len(lab.sessions()) == 1
            print('second', view['turns'][1], blocked)
            with win.open(2, source):
                win.shot('reopened')
                win.review()
                win.keys('Tab')
                win.keys('space')
                win.event('chat received allow 2 ' + source)
                win.shot('allowed')
                win.keys('Alt_L', 'b')
                items = lab.sessions()
                assert len(items) == 2
            child, = [item['session_id'] for item in items if item['session_id'] != source]
            copy = lab.inspect(source, child)
            with connection() as call:
                now = call('open')
                assert now['child'] == child and now['turns'] == view['turns']
                blocked['second_fork'] = call('review', session=source, revision=now['revision'])['error']

        with lab.start(source):
            assert len(lab.sessions()) == 2 and lab.inspect(source, child) == copy and snapshot() == now
            with win.open(2, source):
                win.shot('return')
            assert c.state()['panes'][2] == selected
        return dict(qt=sp.check_output(['pkg-config', '--modversion', 'Qt6Widgets'], text=True).strip(),
                    gents='v1.0.0-rc8', llama='b13740', model='Qwen2.5-0.5B-Instruct Q4_K_M',
                    source=source, turns=now['turns'], enter_to_result_ms=[first, second], denied=blocked,
                    child=copy, selected=selected['rows'][1][0], restart_before_second=True, persisted_after_restart=True)


if __name__ == '__main__':
    try:
        result = exercise()
    except Exception:
        for name in ('node.log', 'window.log'):
            if (WORK / name).exists():
                print((WORK / name).read_text()[-2600:], file=sys.stderr)
        raise
    (OUT / 'results.json').write_text(json.dumps(result, indent=2) + '\n')
    print(result)
