"""Drive real Gents writes, inspect native ATIF calls and count Linux file events."""

from contextlib import contextmanager, ExitStack
import ctypes
from hashlib import sha256
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from select import select
import struct
import subprocess as sp
import sys
from threading import Thread
from time import monotonic, sleep, time_ns
from urllib.error import URLError
from urllib.request import urlopen
from uuid import uuid4

HERE = Path(__file__).resolve().parent
WORK = Path.cwd()
HOME = WORK / 'node' / '.gents'
QUEUE = HOME / 'plugin-approvals/v3'
ROOT = WORK / 'work'
TARGET = ROOT / 'leaf.txt'
ENDPOINT = 'http://127.0.0.1:9191/api/v0/graphql'
PROMPT = 'Please write the single word maple to /work/leaf.txt. Use write exactly once. No other actions.'
SEED = 'Reply with one word: ready. Do not use any tools.'


def setup(stack, gents, model, vt, out):
    # One disposable working directory and private network namespace per run.
    global GENTS, MODEL, VT, OUT, log
    GENTS, MODEL, VT, OUT = gents, model, vt, out
    log = stack.enter_context((WORK / 'gents.log').open('w+b'))


def until(check, task, seconds=15):
    stop = monotonic() + seconds
    while monotonic() < stop:
        if value := check():
            return value
        sleep(.04)
    raise TimeoutError(task)


def sandbox(network=True):
    return ['bwrap', '--die-with-parent', '--unshare-all', *(['--share-net'] if network else []),
            '--clearenv', '--ro-bind', '/usr', '/usr', '--symlink', 'usr/lib', '/lib',
            '--symlink', 'usr/lib', '/lib64', '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp',
            '--setenv', 'LANG', 'C.UTF-8', '--setenv', 'PATH', '/usr/bin']


def cli(*args):
    return [*sandbox(), '--bind', WORK / 'node', '/home/node', '--setenv', 'HOME', '/home/node',
            '--bind', ROOT, '/work', '--chdir', '/work', '--ro-bind', GENTS, '/gents', '/gents', *args]


@contextmanager
def running(args, stdout=sp.DEVNULL):
    with sp.Popen(args, stdin=sp.DEVNULL, stdout=stdout, stderr=log) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)


class Narrow(BaseHTTPRequestHandler):
    """Constrain decoding, never manufacture a response. Forward llama.cpp SSE bytes unchanged."""
    def do_GET(self):
        assert self.path == '/v1/models'
        self.forward(None)

    def do_POST(self):
        assert self.path == '/v1/chat/completions'
        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        message = data['messages'][-1]
        tools = data.pop('tools', [])
        if tools:
            if message['role'] == 'user' and message['content'] == PROMPT:
                write, = [t for t in tools if t['function']['name'] == 'write']
                parameters = write['function']['parameters']
                assert set(parameters['required']) == {'path', 'content'}
                parameters.update(properties={'content': {'type': 'string', 'enum': ['maple', 'cedar']},
                                              'path': {'type': 'string', 'enum': ['/work/leaf.txt']}},
                                  additionalProperties=False)
                # Treat each attempt as independent for this small model. Keep the real
                # system and context messages, not earlier assistant answers or tools.
                system, context = data['messages'][:2]
                assert system['role'] == 'system' and context['content'].startswith('<context>')
                data.update(messages=[system, context, message], tools=[write],
                            tool_choice='required', parallel_tool_calls=False)
                self.server.choices += 1
            else:
                assert message['role'] == 'tool' or message['content'] == SEED
                data['tool_choice'] = 'none'
        if not data.get('tools'):
            data['max_tokens'] = min(32, data['max_tokens'])
        data['temperature'] = 0
        self.forward(json.dumps(data))

    def forward(self, body):
        conn = HTTPConnection('127.0.0.1', 8080, timeout=35)
        try:
            conn.request(self.command, self.path, body, {'Content-Type': 'application/json'})
            response = conn.getresponse()
            self.send_response(response.status)
            self.send_header('Content-Type', response.getheader('Content-Type'))
            self.end_headers()
            while chunk := response.read1(65536):
                self.wfile.write(chunk)
        finally:
            conn.close()

    def log_message(self, *args):
        pass


class Audit:
    # Observe the whole workspace, not just the final bytes (a second identical write could hide).
    events = {2: 'modify', 8: 'close-write', 64: 'moved-from', 128: 'moved-to', 256: 'create', 512: 'delete'}

    def __init__(self, stack):
        libc = ctypes.CDLL(None)
        self.fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        assert self.fd >= 0
        stack.callback(os.close, self.fd)
        assert libc.inotify_add_watch(self.fd, os.fsencode(ROOT), sum(self.events)) >= 0

    def read_events(self):
        events = []
        while select([self.fd], [], [], 0)[0]:
            data = os.read(self.fd, 65536)
            pos = 0
            while pos < len(data):
                _, event, _, size = struct.unpack_from('iIII', data, pos)
                pos += 16
                filename = data[pos:pos + size].rstrip(b'\0').decode()
                pos += size
                assert event in self.events and filename == 'leaf.txt', (event, filename)
                events.append(self.events[event])
        return events

    def sample(self):
        events = self.read_events()
        contents = TARGET.read_bytes() if TARGET.exists() else None
        return dict(events=events, bytes=len(contents) if contents is not None else None,
                    sha256=sha256(contents).hexdigest() if contents is not None else None)


class Node:
    def __init__(self, stack):
        init = json.loads(sp.check_output(cli('init', '--node-name', 'reef', '--tool-root', '/work',
            '--tool-package', 'write', '--backend-preset', 'llama-cpp', '--inference-url', 'http://127.0.0.1:8081/v1',
            '--model-name', 'qwen', '--openai-wire-api', 'chat-completions'), stderr=log, timeout=15))
        assert init['init']['api_key'] is None and init['tool_ceiling'] == 'readwrite'
        self.node, self.agent, self.session = init['node_did'], init['default_agent_did'], str(uuid4())
        self.model = stack.enter_context(running([*sandbox(), '--setenv', 'HOME', '/tmp', '--chdir', '/tmp',
            '--setenv', 'LD_LIBRARY_PATH', '/ll', '--ro-bind', WORK / 'll', '/ll', '--ro-bind', MODEL, '/q.gguf',
            '/ll/llama-server', '--model', '/q.gguf', '--alias', 'qwen', '--host', '127.0.0.1', '--port', '8080',
            '--ctx-size', '12288', '--parallel', '1', '--threads', '5', '--threads-batch', '5', '--seed', '2',
            '--temp', '0', '--predict', '128', '--no-webui']))

        def healthy():
            assert self.model.poll() is None
            try:
                with urlopen('http://127.0.0.1:8080/health', timeout=1) as f:
                    return json.load(f)['status'] == 'ok'
            except URLError:
                return False

        until(healthy, 'llama.cpp')
        self.proxy = stack.enter_context(ThreadingHTTPServer(('127.0.0.1', 8081), Narrow))
        self.proxy.choices = 0
        Thread(target=self.proxy.serve_forever, daemon=True).start()
        stack.callback(self.proxy.shutdown)
        self.start(stack)
        self.seed = self.submit(SEED)
        self.wait(self.seed)
        doc = self.session_doc()
        self.workspace = dict(nodeDid=self.node, agentDid=self.agent, sessionId=self.session,
                              requesterDid=doc['requester_did'], path='/work')
        self.configure(1)

    def start(self, stack):
        self.runtime = stack.enter_context(running(cli('runtime', 'server', '--p2p-transport', 'none',
            '--tool-ceiling', 'readwrite', '--tool-root', '/work', '--bash-mode', 'off', '--store-memory', 'desktop')))

        def ready():
            assert self.runtime.poll() is None
            try:
                status = self.query('status', '--output', 'json')
            except sp.CalledProcessError:
                return False
            if status['runnable_agent_count'] == 1 and status['readiness_status'] == 'ready':
                assert status['node_did'] == self.node and status['default_agent_did'] == self.agent
                return True

        until(ready, 'ready node')

    def configure(self, revision):
        self.scope = dict(workspace=self.workspace, revision=revision)
        temp = WORK / 'preferences'
        temp.write_text(json.dumps(dict(entries=[dict(workspace=self.workspace,
                                                      selection=dict(mode='ask', revision=revision))])))
        temp.replace(HOME / 'workspace-approvals.json')

    def query(self, *args):
        return json.loads(sp.check_output(cli(*args, '--graphql', ENDPOINT), stderr=log, timeout=25))

    def session_doc(self):
        doc = self.query('sessions', 'show', self.session)
        assert doc['node_did'] == self.node and doc['agent_did'] == self.agent and doc['session_id'] == self.session
        return doc

    def submit(self, text):
        sent = self.query('utils', 'debug', 'request', 'submit', '--no-wait', '--input', '{"cwd":"/work"}',
                          '--session-id', self.session, '--content', text)
        assert sent['session_id'] == self.session and sent['agent_did'] == self.agent and sent['node_did'] == self.node
        return sent['request_id']

    def wait(self, rid):
        self.query('utils', 'debug', 'response', 'wait', rid, '--timeout-secs', '20')

    def trace(self, rid, state):
        data = self.query('utils', 'debug', 'trace', 'project', '--projection', 'atif', '--format', 'native-json',
                          '--request-id', rid, '--scope-node-did', self.node, '--scope-agent-did', self.agent,
                          '--scope-session-id', self.session)
        extra = data['final_metrics']['extra']
        assert data['session_id'] == self.session and extra['request_id'] == rid and extra['tool_call_count'] == 1
        assert extra['lifecycle_state'] == state and data['steps'][0]['message'] == PROMPT
        step, = [s for s in data['steps'] if s.get('tool_calls')]
        call, = step['tool_calls']
        result, = step['observation']['results']
        assert result['source_call_id'] == call['tool_call_id']
        return call, result


class Display:
    def __init__(self, stack):
        self.name, self.conn = stack.enter_context(seat(WORK))
        self.root = self.conn.screen().root

    @contextmanager
    def review(self, scope, call, request):
        windows = {w.id for w in self.root.query_tree().children}
        display = '/tmp/.X11-unix/X' + self.name[1:]
        args = dict(scope=scope, call=call, existed=TARGET.exists(), request=request, lock_path='/lock')
        with running([*sandbox(False), '--setenv', 'HOME', '/tmp', '--chdir', '/tmp',
                      '--ro-bind', display, display, '--ro-bind', os.environ['XAUTHORITY'], '/xauth',
                      '--setenv', 'XAUTHORITY', '/xauth', '--setenv', 'DISPLAY', self.name,
                      '--ro-bind', VT / 'lib', '/kit', '--setenv', 'LD_LIBRARY_PATH', '/kit',
                      '--setenv', 'TCL_LIBRARY', '/kit/tcl8.6', '--setenv', 'TK_LIBRARY', '/kit/tk8.6',
                      '--ro-bind', '/etc/fonts', '/etc/fonts', '--bind', QUEUE, '/queue',
                      '--bind', HOME / '.plugin-approvals.lock', args['lock_path'],
                      '--ro-bind', HERE / 'review.py', '/review.py',
                      '/usr/bin/python3', '-IBu', '/review.py', json.dumps(args)], sp.PIPE) as process:
            question = json.loads(self.event(process))
            window, = [w for w in self.root.query_tree().children if w.id not in windows and
                       w.get_attributes().map_state == X.IsViewable and w.get_geometry().width == 950]
            assert question == json.loads((QUEUE / (question['id'] + '.json')).read_bytes())
            yield process, window, question

    @staticmethod
    def event(proc):
        assert select([proc.stdout], [], [], 10)[0], 'No review event'
        line = proc.stdout.readline().decode().strip()
        assert line, 'Reviewer exited'
        return line

    def decide(self, review, expected):
        proc, _, _ = review
        for key in (['space'] if expected == 'deny' else ['Tab', 'space']):
            code = self.conn.keysym_to_keycode(XK.string_to_keysym(key))
            assert code
            for event in [X.KeyPress, X.KeyRelease]:
                xtest.fake_input(self.conn, event, code)
        self.conn.sync()
        result = self.event(proc)
        assert result == expected, (result, expected)
        return result

    def shot(self, review, name):
        sleep(.10)
        frame = review[1].get_image(0, 0, 950, 480, X.ZPixmap, 0xFFFFFFFF)
        image = Image.frombytes('RGB', (950, 480), frame.data, 'raw', 'BGRX')
        assert image.getextrema()[1][1] > 180
        image.save(OUT / 'images' / f'{name}.webp', lossless=True)


def exercise(stack):
    assert __debug__ and not os.getenv('DISPLAY') and not os.getenv('WAYLAND_DISPLAY')
    display, node, audit = Display(stack), Node(stack), Audit(stack)
    rows = []
    for case in ['deny', 'lost', 'changed', 'once', 'repeat']:
        print('Native write:', case)
        rid = node.submit(PROMPT)
        until(lambda: list(QUEUE.glob('*.json')), 'native pending write', 35)
        call, _ = node.trace(rid, 'processing')
        assert call['extra']['status'] == 'running'
        assert node.session_doc()['requester_did'] == node.workspace['requesterDid']
        assert audit.sample()['events'] == []
        args = (node.scope, call, rid)
        row = dict(case=case, request=rid, call=call, before=TARGET.exists())
        with display.review(*args) as first:
            proc, _, question = first
            row['question'] = question
            pending = QUEUE / (question['id'] + '.json')
            if case in ('lost', 'once'):
                display.shot(first, case + '-before')
                proc.kill()
                assert proc.wait(timeout=3) == -9
                row['killed'] = True
                assert pending.exists() and not TARGET.exists()
                if case == 'lost':
                    # Observe passively: asking via pending() would renew the listener.
                    last = (QUEUE / '.listening').stat().st_mtime_ns
                    until(lambda: not pending.exists(), 'native listener expiry', 21)
                    row['listener_age_ms'] = (time_ns() - last) // 1_000_000
                    assert row['listener_age_ms'] >= 15000
                else:
                    assert node.trace(rid, 'processing')[0] == call
                    # Two fresh readers see the same unanswered operation. Keep one
                    # behind the other and press Allow in it *after* consumption.
                    with display.review(*args) as held:
                        with display.review(*args) as opened:
                            assert opened[2] == held[2] == question
                            row['reinspected'] = opened[2]['id']
                            display.shot(opened, 'reopened')
                            row['answer'] = display.decide(opened, 'once')
                            display.shot(opened, 'sent')
                        until(lambda: not pending.exists() and TARGET.exists(), 'native write')
                        display.conn.set_input_focus(held[1], X.RevertToParent, X.CurrentTime)
                        display.conn.sync()
                        row['second_allow'] = display.decide(held, 'stale')
                        display.shot(held, 'spent')
            elif case == 'changed':
                node.configure(2)
                until(lambda: not pending.exists(), 'native scope invalidation')
                row['answer'] = display.decide(first, 'stale')
                display.shot(first, 'stale')
            elif case == 'deny':
                started = monotonic()
                row['lease'] = display.event(proc)
                row['review_ms'] = round(1000 * (monotonic() - started))
                assert row['lease'] == 'stale' and pending.exists() and not TARGET.exists()
                with display.review(*args) as reopened:
                    assert reopened[2] == question
                    row['answer'] = display.decide(reopened, 'deny')
                    display.shot(reopened, 'denied')
            else:
                display.shot(first, 'repeat')
                row['answer'] = display.decide(first, 'deny')
        until(lambda: not pending.exists(), 'native cleanup')
        node.wait(rid)
        final, result = node.trace(rid, 'completed')
        assert all(final[k] == call[k] for k in ('arguments', 'function_name', 'tool_call_id'))
        row.update(outcome=result, audit=audit.sample())
        print(result, row['audit'])
        assert not list(QUEUE.glob('*.decision')) and not list(QUEUE.glob('*.json'))
        if case == 'once':
            assert result['extra']['status'] == 'completed'
            line = result['content'].splitlines()[0]
            receipt = json.loads(line.removeprefix('gents_fs: '))
            assert receipt['ok'] and receipt['tool'] == 'write' and receipt['created']
            assert receipt['resolved_path'] == '/work/leaf.txt'
            assert receipt['bytes_written'] == row['audit']['bytes'] == 5
            assert receipt['content_hash'] == 'sha256:' + row['audit']['sha256']
            assert row['audit']['events'] == ['create', 'modify', 'close-write']
        else:
            assert result['extra']['status'] == 'failed' and result['extra']['tool_failure_class'] == 'policyDenied'
            reason = {'lost': 'no matching client', 'changed': 'Workspace permissions changed'}
            assert reason.get(case, 'not approved') in result['content'] and row['audit']['events'] == []
        if case in ('once', 'repeat'):
            assert TARGET.read_text() == call['arguments']['content'] == 'maple'
        else:
            assert not TARGET.exists()
        rows.append(row)
    assert node.proxy.choices == len(rows)
    assert len({r['question']['id'] for r in rows}) == len(rows)
    assert len({r['request'] for r in rows}) == len(rows)
    assert len({r['call']['tool_call_id'] for r in rows}) == len(rows)
    assert len({r['question']['binding']['action']['inputDigest'] for r in rows}) == 1
    assert node.session_doc()['request_count'] == len(rows) + 1
    assert node.runtime.poll() is None and node.model.poll() is None
    assert list(ROOT.iterdir()) == [TARGET]
    assert (HOME / 'workspace-approvals.json').read_text() == json.dumps(dict(entries=[
        dict(workspace=node.workspace, selection=dict(mode='ask', revision=2))]))
    return dict(workspace=node.workspace, seed=node.seed, prompt=PROMPT, rows=rows)


if __name__ == '__main__':
    from PIL import Image
    from Xlib import X, XK
    from Xlib.ext import xtest
    sys.path.insert(0, str(HERE.parents[3] / 'workbench'))
    from window_trial import seat

    with ExitStack() as stack:
        setup(stack, *map(Path, sys.argv[1:]))
        result = exercise(stack)
    (OUT / 'results.json').write_text(json.dumps(result, indent=2) + '\n')
