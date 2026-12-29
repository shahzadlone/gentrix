"""Keyboard-only Qt exercise against a disposable Gents node and private X server."""

import json
import os
from pathlib import Path
from secrets import randbelow
import signal
import subprocess as sp
import sys
from time import monotonic, sleep

from desktop import Window, milliseconds
from frontier.gents.trial import screen
from ownership.gents import trial

HERE = Path(__file__).resolve().parent
QUESTION = 'Write one short sentence about a moonlit lake. Do not use tools.'
FOLLOW = 'Which bird would you expect there?'


class Prose(trial.Narrow):
    """Same pinned llama.cpp; allow free user text, never offer a tool."""

    def do_POST(self):
        assert self.path == '/v1/chat/completions'
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if body.pop('tools', None):
            body['tool_choice'] = 'none'
        body['temperature'] = 0
        body['max_tokens'] = min(48, body['max_tokens'])
        if body['messages'][-1]['role'] == 'user':
            self.server.users.append(body['messages'][-1]['content'])
        self.forward(json.dumps(body))


class View(Window):
    def state(self, **expected):
        def check():
            report = self.report(self.win)
            if report and all(report[k] == v for k, v in expected.items()):
                return report

        try:
            return trial.until(check, str(expected), seconds=25 if expected.get('busy') is False else 6)
        except TimeoutError:
            print('Last Qt state:', self.report(self.win))
            raise

    def shot(self, name, caption):
        sleep(.08)  # Allow the backing store to flush after the property change.
        self.capture(name, caption)
        old, _ = self.shots[-1]
        stem = 'conversation-' + name
        (self.images / (old + '.webp')).rename(self.images / (stem + '.webp'))
        self.shots[-1] = [stem, caption]


def witness(node, ids):
    doc = node.session_doc()
    assert doc['request_count'] == len(ids)
    assert doc['observation']['latest_request']['request_id'] == ids[-1]
    assert doc['requester_did'] == node.workspace['requesterDid']
    return doc['request_count']


def check_reply(node, state, ids, text):
    rid = state['ids'][-1]
    assert rid not in ids and state['ids'] == ids + [rid]
    ids.append(rid)
    witness(node, ids)
    # Independent of the ATIF reader: use Gents' canonical terminal selection.
    data = node.query('utils', 'debug', 'response', 'show', rid)
    request = data['request']
    assert request['request_id'] == rid and request['session_id'] == node.session
    assert request['lifecycle_state'] == 'completed' and data['output']['header']['outcome'] == 'complete'
    message = data['output']['message']
    assert message['role'] == 'assistant'
    reply, = [block['text'] for block in message['content']]
    assert reply.strip() and text in state['history'] and reply in state['history']
    return dict(id=rid, question=text, reply=reply)


def exercise(Lab, stack, STAGE, MODEL, ROOT, OUT, call, do, pane, output):
    assert not os.getenv('DISPLAY') and not os.getenv('WAYLAND_DISPLAY')
    sp.run(['bash', HERE / 'build.sh'], check=True, timeout=40)
    trial.setup(stack, Path(os.environ['GENTS']), MODEL, None, OUT)
    node = trial.Node(stack)
    node.proxy.users = []
    node.proxy.RequestHandlerClass = Prose
    Path('conversation.json').write_text(json.dumps(dict(workspace=node.workspace, seed=node.seed)))
    draft_file = ROOT / (node.session + '.draft')
    # Every campaign lane runs as PID 1; do not derive the display from it.
    display = ':' + str(30000 + randbelow(16000))
    conn = stack.enter_context(screen(ROOT / 'seat', display, ['Xvfb', '-screen', '0', '1440x960x24']))
    env = dict(os.environ, DISPLAY=display, QT_QPA_PLATFORM='xcb', QT_SCALE_FACTOR='1',
               LIBGL_ALWAYS_SOFTWARE='1', DBUS_SESSION_BUS_ADDRESS='disabled:', GENTRIX_DESKTOP_OBSERVE='1')
    ids, turns, counts, elapsed = [], [], {}, {}

    def open_host():
        host = sp.Popen(['./conversation-host', sys.executable, HERE / 'reader.py'], env=env,
                        stdin=sp.DEVNULL)
        stack.callback(host.wait, 4)
        stack.callback(host.kill)
        return View(host, conn, OUT / 'images')

    def send(view, text):
        view.state(focused=True, draft=text, send=True)
        start = monotonic()
        view.key('Control_L+Return')
        view.state(busy=True, pending=True, send=False)
        # A second accelerator while the first transaction owns the editor.
        view.key('Control_L+Return')
        result = view.state(busy=False, online=True, pending=False, draft='', send=False)
        latency = milliseconds(start)
        turn = check_reply(node, result, ids, text)
        turn['observed_ms'] = latency
        turns.append(turn)
        assert json.loads(draft_file.read_bytes())['text'] == ''
        return result

    try:
        ui = open_host()
        opened = ui.state(focused=True, editable=True, readonly=True, online=True, busy=False,
                          editor='Message to Qwen', reader='Conversation history', send=False, draft='')
        turns.append(check_reply(node, opened, ids, trial.SEED))
        assert ids == [node.seed]
        ui.type(QUESTION)
        live = send(ui, QUESTION)
        counts['first_send'] = witness(node, ids)
        ui.shot('reply', 'The keyboard submission and local model reply, read back from the Gents session.')

        # Select the first word in the immutable transcript and copy it into the draft.
        ui.key('Control_L+1')
        ui.state(reading=True)
        ui.key('Control_L+Home')
        ui.key('Down')
        ui.key('Home')
        for _ in range(5):
            ui.key('Shift_L+Right')
        copied = ui.state(selection='Reply')['selection']
        ui.key('Control_L+c')
        ui.key('Control_L+2')
        ui.key('Control_L+v')
        ui.state(draft=copied, history=live['history'])
        ui.key('Control_L+z')
        ui.state(draft='')
        ui.type(FOLLOW)
        ui.key('Return')
        ui.type('Name two.')
        ui.key('Left')
        for _ in range(3):
            ui.key('Shift_L+Left')
        first = ui.state(selected='two', draft=FOLLOW + '\nName two.', focused=True)
        counts['before_cut'] = witness(node, ids)
        node.runtime.kill()
        assert node.runtime.wait(timeout=4) == -signal.SIGKILL
        ui.key('F5')
        down = ui.state(online=False, busy=False, send=False, selected='two', focused=True,
                        history=live['history'], draft=first['draft'], cursor=first['cursor'], anchor=first['anchor'])
        ui.key('Control_L+Return')
        ui.type('one')
        revised = FOLLOW + '\nName one.'
        ui.state(draft=revised, online=False)
        ui.key('Control_L+z')
        ui.state(draft=first['draft'])
        ui.key('Control_L+Shift_L+z')
        ui.state(draft=revised)
        for _ in range(3):
            ui.key('Shift_L+Left')
        retained = dict(draft=revised, focused=True, cursor=down['cursor'], anchor=down['anchor'], selected='one')
        ui.state(**retained, online=False, send=False, pending=False)
        ui.shot('offline', 'Gents has stopped. The last transcript stays visible; selection, replacement and undo still work. Send is disabled.')
        node.start(stack)
        start = monotonic()
        ui.key('F5')
        ui.state(**retained, online=True, busy=False, send=True, history=live['history'])
        elapsed['refresh_ms'] = milliseconds(start)
        counts['reconnected'] = witness(node, ids)
        ui.app.kill()
        assert ui.app.wait(timeout=4) == -signal.SIGKILL
        disk = json.loads(draft_file.read_bytes())
        assert disk == dict(text=revised, pending=False, cursor=down['cursor'], anchor=down['anchor'],
                            workspace=node.workspace, ids=ids)
        start = monotonic()
        again = open_host()
        assert again.app.pid != ui.app.pid
        again.state(**retained, restored=True, online=True, busy=False, history=live['history'], ids=ids)
        elapsed['reopen_ms'] = milliseconds(start)
        counts['reopened'] = witness(node, ids)
        again.shot('reopened', 'A new Qt process loads the local two-line draft and backwards selection. The reader has fetched the same two completed turns.')
        again.type('just one')
        final = revised.replace('one.', 'just one.')
        again.state(draft=final, restored=False)
        counts['edited'] = witness(node, ids)
        result = send(again, final)
        counts['second_send'] = witness(node, ids)
        assert result['history'].startswith(live['history'])
        forwards = [node.proxy.users.count(text) for text in (QUESTION, final)]
        assert forwards == [1, 1] and revised not in node.proxy.users and first['draft'] not in node.proxy.users
        assert node.proxy.choices == 0 and not list(trial.ROOT.iterdir())
        again.shot('sent', 'Only the next explicit send adds a third turn. The text now says “just one”; the local draft is clear.')
        return dict(qt=opened['qt'], session=node.session, turns=turns, request_counts=counts,
                    selection=[disk['anchor'], disk['cursor']], restored=disk['text'], copied=copied,
                    accessibility={k: opened[k] for k in ('editor', 'reader', 'editable', 'readonly')},
                    offline_undo_redo=True, inference_matches=forwards,
                    timings=elapsed, shots=ui.shots + again.shots)
    except (AssertionError, RuntimeError, TimeoutError):
        if Path('reader.log').exists():
            print(Path('reader.log').read_text()[-1400:])
        raise
