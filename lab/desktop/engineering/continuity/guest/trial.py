"""Exercise two transports to the same Qt presentation and one real, isolated Gents node."""

from contextlib import contextmanager, ExitStack
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess as sp
import sys
from time import monotonic, sleep

import gi
from PIL import Image
from Xlib import X, XK
from Xlib.ext import xtest

gi.require_version('Atspi', '2.0')
from gi.repository import Atspi, GLib

from provider import digest, ENDPOINT, CAPS

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3] / 'workbench'))
from journey import wait_for, workspace
from window_trial import seat

BIN, GENTS, WORK, OUT = map(Path, sys.argv[1:])
HOME = WORK / 'node'
WIRE = WORK / 'wire'
ADDRESS = WIRE / 'guest'
WIDTH, HEIGHT = 1420, 900
NOTE = 'check file mode'
PIN = 'edc72d85f5a1bb1923fc0eca09077a1d9fd92b491e5e42ecb445546c0d882f72'


def ms(start):
    return round(1000 * (monotonic() - start), 1)


@contextmanager
def running(args, **kwargs):
    proc = sp.Popen(args, stdin=sp.DEVNULL, start_new_session=True, **kwargs)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGCONT)
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=5)


def kill(proc):
    os.killpg(proc.pid, signal.SIGKILL)
    proc.wait(timeout=4)


class Node:
    def __init__(self):
        HOME.mkdir()
        WIRE.mkdir()
        self.env = dict(HOME=str(HOME), LANG='C.UTF-8', PATH='/usr/bin')
        self.log = (WORK / 'node.log').open('wb')
        self.release = self.run('runtime', 'version').stdout.decode().splitlines()[0]
        self.run('init', '--node-name', 'ridges', '--tool-package', 'readonly')
        self.node = None

    def run(self, *args, check=True):
        return sp.run([GENTS, *args], env=self.env, cwd=HOME, stdin=sp.DEVNULL,
                      stdout=sp.PIPE, stderr=self.log, timeout=20, check=check)

    def start(self, stack):
        self.server = stack.enter_context(running(
            [GENTS, 'runtime', 'server', '--p2p-transport', 'none', '--tool-ceiling',
             'meta-only', '--bash-mode', 'off', '--store-memory', 'desktop'],
            cwd=HOME, env=self.env, stdout=self.log, stderr=self.log))

        def ready():
            assert self.server.poll() is None
            result = self.run('status', '--output', 'json', '--graphql', ENDPOINT, check=False)
            if result.returncode == 0:
                data = json.loads(result.stdout)
                if data['process_state'] == 'ready':
                    return digest(data['node_did'])

        identity = wait_for(ready, 'Gents readiness')
        assert self.node is None or identity == self.node
        self.node = identity

    def provider(self, stack):
        # The adapter needs the disposable CLI identity, not the workspace or the display.
        audit = WORK / 'audit'
        before = audit.read_text().count('listening') if audit.exists() else 0
        proc = stack.enter_context(running([
            'bwrap', '--die-with-parent', '--unshare-all', '--share-net', '--clearenv',
            '--ro-bind', '/usr', '/usr', '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib', '/lib64',
            '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--chdir', '/tmp',
            '--ro-bind', HOME, HOME, '--setenv', 'HOME', HOME, '--setenv', 'PATH', '/usr/bin',
            '--ro-bind', GENTS, '/gents', '--bind', WIRE, '/wire',
            '--ro-bind', HERE / 'provider.py', '/reader.py', '/usr/bin/python3', '-IBu', '/reader.py', self.node,
        ], stdout=stack.enter_context(audit.open('ab'))))
        wait_for(lambda: audit.read_text().count('listening') > before, 'isolated provider')
        return proc


def permissions(node):
    results = {}
    attach = dict(v=1, op='attach', caps=CAPS, node=node)

    @contextmanager
    def session():
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(3)
            conn.connect(str(ADDRESS))
            with conn.makefile('rb') as stream:
                def request(message):
                    conn.sendall(json.dumps(message).encode() + b'\n')
                    return json.loads(stream.readline(8193))
                yield request

    def refused(name, reply, code):
        assert reply == {'error': code}, name
        results[name] = code

    for name, message, code in [
        ('read before attach', dict(v=1, op='status'), 'attach'),
        ('wrong node', dict(attach, node='0' * 64), 'identity'),
        ('unsupported version', dict(attach, v=2), 'version'),
        ('boolean version', dict(attach, v=True), 'version'),
        ('extra authority', dict(attach, caps=CAPS + ['send']), 'scope'),
        ('oversize', dict(attach, padding='x' * 1024), 'limit'),
    ]:
        with session() as send:
            refused(name, send(message), code)
    with session() as send:
        view = send(dict(attach, caps=['status']))
        assert view['caps'] == ['status']
        refused('status reader asks for tools', send(dict(v=1, op='tools', seq=1, lease=view['lease'])), 'scope')
    with session() as send:
        old = dict(v=1, op='status', seq=1, lease=send(attach)['lease'])
        assert send(old)['seq'] == 1
        refused('same read twice', send(old), 'stale')
    with session() as send:
        fresh = send(attach)
        assert fresh['lease'] != old['lease']
        refused('prior attachment at same sequence', send(old), 'stale')
    with session() as send:
        refused('arbitrary arguments', send(dict(old, lease=send(attach)['lease'], argv=['status'])), 'format')
    return results


def walk(parent):
    for index in range(parent.get_child_count()):
        child = parent.get_child_at_index(index)
        if child is not None:
            yield child
            if child.get_role() != Atspi.Role.TABLE:
                yield from walk(child)


def accessible(name):
    # Refresh per observation. No retained accessibility object is acted on after a loss.
    while GLib.MainContext.default().iteration(False):
        pass
    for obj in walk(Atspi.get_desktop(0)):
        if obj.get_name() == name:
            return obj
    return None


def state(obj, key):
    return obj.get_state_set().contains(getattr(Atspi.StateType, key))


def observe():
    note = accessible('Local note')
    table = accessible('Node readings')
    tools = accessible('Read tool sets')
    assert note and table and tools
    rows = [[table.get_accessible_at(r, c).get_name() for c in range(2)] for r in range(table.get_n_rows())]
    chosen = [row[0] for n, row in enumerate(rows) if table.is_row_selected(n)]
    return dict(note=Atspi.Text.get_text(note, 0, -1), editable=state(note, 'EDITABLE'), focused=state(note, 'FOCUSED'),
                roles=[obj.get_role_name() for obj in (note, table, tools)], tool_enabled=state(tools, 'ENABLED'),
                rows=rows, selection=chosen)


class View:
    def __init__(self, trial, name, conn, backend, node):
        self.t, self.c, self.backend, self.node = trial, conn, backend, node
        self.root = conn.screen().root
        self.env = dict(os.environ, QT_QPA_PLATFORM=backend, GENTRIX_TRACE='1',
                        TRIAL_NODE=node.node, TRIAL_GUEST=str(ADDRESS))
        if backend == 'xcb':
            self.env['DISPLAY'] = name
        else:
            self.env.pop('DISPLAY', None)
            self.env.pop('XAUTHORITY', None)
            self.env.update(WAYLAND_DISPLAY='cooperative', QT_WAYLAND_DISABLE_WINDOWDECORATION='1')
        self.log = WORK / (backend + '.log')
        self.aim = 0
        self.events = []

    def locate(self):
        for win in self.root.query_tree().children:
            if win.get_attributes().map_state == X.IsViewable and win.get_geometry().width > 700:
                return win

    def start(self, stack):
        self.aim = 0
        self.qt = stack.enter_context(running([WORK / 'guest-window', self.t.root / 'workspace'], env=self.env,
            stderr=stack.enter_context(self.log.open('wb'))))
        if self.backend == 'xcb':
            self.win = wait_for(self.locate, 'Qt mapped')
            self.win.configure(x=0, y=0, width=WIDTH, height=HEIGHT)
        self.win.set_input_focus(X.RevertToParent, X.CurrentTime)
        self.c.sync()
        self.await_event('guest platform ' + self.backend)
        self.await_event('layout ')
        sleep(.18)
        wait_for(lambda: accessible('Local note'), 'AT-SPI registration')

    def await_event(self, message):
        def check():
            if self.qt.poll() is not None:
                raise RuntimeError(self.log.read_text())
            text = self.log.read_text()
            pos = text.find('workspace: ' + message, self.aim)
            if pos >= 0:
                self.aim = text.find('\n', pos) + 1
                return True
        try:
            wait_for(check, message)
        except TimeoutError:
            print(self.log.read_text(), file=sys.stderr)
            raise

    def key(self, key, down):
        code = self.c.keysym_to_keycode(XK.string_to_keysym(key))
        assert code
        xtest.fake_input(self.c, X.KeyPress if down else X.KeyRelease, code)
        self.c.sync()

    def keys(self, *chord):
        for key in chord:
            self.key(key, True)
        for key in reversed(chord):
            self.key(key, False)

    def type(self, text):
        for ch in text:
            self.keys('space' if ch == ' ' else ch)

    def read(self, op):
        start = monotonic()
        self.keys('Alt_L', 'g' if op == 'attach' else 't')
        self.await_event('guest received ' + op)
        self.events.append([op, ms(start)])

    def shot(self, label):
        sleep(.16)
        im = self.win.get_image(0, 0, WIDTH, HEIGHT, X.ZPixmap, 0xFFFFFFFF)
        picture = Image.frombytes('RGB', (WIDTH, HEIGHT), im.data, 'raw', 'BGRX')
        assert picture.getextrema()[1][1] > 180
        picture.save(OUT / 'images' / f'{self.backend}-{label}.webp', lossless=True)

    def drag(self):
        def width():
            return int(self.log.read_text().split('guest width ')[-1].splitlines()[0])
        before = width()
        x = WIDTH - 10 - before - 6
        xtest.fake_input(self.c, X.MotionNotify, x=x, y=320)
        xtest.fake_input(self.c, X.ButtonPress, 1)
        for i in range(1, 9):
            xtest.fake_input(self.c, X.MotionNotify, x=x + i * 10, y=320)
            self.c.sync()
            sleep(.024)
        xtest.fake_input(self.c, X.ButtonRelease, 1)
        self.c.sync()
        wait_for(lambda: width() == before - 80, 'native splitter drag')
        return [before, width()]

    def writer(self):
        inventory, = self.t.inventory()
        fields = inventory.split()
        assert fields[10] == self.shell
        return 'held' in fields

    def echo(self, word):
        self.keys('Control_L', 'l')
        self.keys('Control_L', 'Shift_L', 't')
        self.await_event('accepted take')
        self.type('echo ' + word)
        self.keys('Return')
        self.await_event('accepted send')
        wait_for(lambda: word in self.t.client.state()['panes'][0]['text'].splitlines(), 'PTY output')
        assert self.writer()

    def exercise(self, stack, provider):
        c = self.t.start()
        self.shell = self.t.inventory()[0].split()[10]
        files = c.act('launch', host='home', tool='files')['panes'][1]
        data = c.act('open', pane=files['id'], pin=files['pin'])['panes'][2]
        prior = c.act('select', pane=data['id'], row=1)['panes'][2]
        self.start(stack)
        self.echo('spruce')
        self.read('attach')
        wait_for(lambda: not self.writer(), 'writer release on guest entry')
        self.read('tools')
        for _ in range(3):
            self.keys('Down')
        self.keys('Alt_L', 'd')
        self.type(NOTE)
        self.keys('Control_L', 'Shift_L', 't')
        self.keys('Return')
        self.shot('reading')
        initial = observe()
        print(self.backend, initial)
        assert initial['editable'] and initial['focused'] and initial['note'] == NOTE
        assert initial['tool_enabled'] and initial['selection'] == ['Unavailable agents']
        assert ['Standard Read-Only Tools', 'ReadOnly'] in initial['rows']
        assert not self.writer() and NOTE not in c.state()['panes'][0]['text']
        widths = self.drag()
        assert observe()['note'] == NOTE

        # A real press starts on the enabled tool button. Remove the provider before release.
        self.keys('Alt_L', 'v')
        self.keys('Shift_L', 'Tab')
        wait_for(lambda: state(accessible('Read tool sets'), 'FOCUSED'), 'keyboard focus on tools')
        self.key('space', True)
        self.await_event('guest tools pressed')
        start = monotonic()
        kill(provider)
        self.await_event('guest detached Provider offline')
        loss = ms(start)
        self.key('space', False)
        self.echo('survived')
        next_command = ms(start)
        self.shot('loss')
        offline = observe()
        assert not offline['tool_enabled'] and offline['note'] == NOTE and offline['rows'] == initial['rows']
        self.provider = self.node.provider(stack)
        self.read('attach')
        assert observe()['selection'] == initial['selection']
        self.read('tools')
        assert observe()['rows'] == initial['rows']

        # Hold a real read in the transport, revoke on park and let the answer arrive late.
        os.killpg(self.provider.pid, signal.SIGSTOP)
        self.keys('Alt_L', 't')
        self.await_event('guest request tools')
        self.keys('Control_L', 'p')
        self.await_event('accepted park')
        parked = c.state()
        assert parked['parked'] and not parked['panes'] and not self.writer()
        self.shot('park')
        hidden = accessible('Local note')
        parked_access = dict(found=hidden is not None,
                             showing=bool(hidden and state(hidden, 'SHOWING')),
                             readable=bool(hidden and Atspi.Text.get_text(hidden, 0, -1) == NOTE))
        assert not hidden or not Atspi.Text.get_text(hidden, 0, -1)
        self.keys('Alt_L', 'g')
        self.keys('Control_L', 'p')
        self.await_event('accepted recover')
        self.keys('Alt_L', 't')
        os.killpg(self.provider.pid, signal.SIGCONT)
        wait_for(lambda: (WORK / 'audit').read_text().split('listening\n')[-1].count('tools\n') == 2,
                 'abandoned read completed in provider')
        self.shot('return')
        recovered = observe()
        assert recovered['editable'] and recovered['note'] == NOTE and recovered['selection'] == initial['selection']
        assert not recovered['tool_enabled'] and not self.writer()
        assert self.log.read_text().count('guest received tools') == 2
        assert self.log.read_text().count('guest request attach') == 2

        # Exercise AT-SPI Action, not merely a role lookup.
        button = accessible('Attach node')
        assert button.do_action(0)
        self.await_event('guest received attach')
        os.killpg(self.provider.pid, signal.SIGSTOP)
        start = monotonic()
        self.keys('Alt_L', 't')
        self.await_event('guest request tools')
        self.echo('during')
        during = ms(start)
        self.await_event('guest detached Read timed out')
        timeout = ms(start)
        os.killpg(self.provider.pid, signal.SIGCONT)
        assert during < timeout and observe()['note'] == NOTE
        self.read('attach')
        self.read('tools')
        self.shot('rejoin')
        assert observe()['selection'] == initial['selection']
        assert self.node.server.poll() is None
        assert self.log.read_text().count('guest request tools') == 5

        # Kill the renderer, not the reader or the node. The note was explicitly RAM only.
        kill(self.qt)
        wait_for(lambda: not accessible('Local note'), 'old view removal')
        self.start(stack)
        fresh = observe()
        assert not fresh['note'] and not fresh['rows'] and not fresh['tool_enabled']
        assert self.provider.poll() is None and not self.writer()
        self.read('attach')
        self.read('tools')
        assert observe()['rows'] == initial['rows']
        assert c.state()['panes'][2] == prior and self.node.server.poll() is None
        return dict(atspi=initial, guest_width=widths, kill_to_stale_ms=loss,
                    kill_to_echo_ms=next_command, during_stall_echo_ms=during, timeout_ms=timeout,
                    same_shell=True, data_selection=prior['rows'][1][0],
                    stale_input='space released after loss; no extra read',
                    late='finished after recovery; not applied', attach_by_atspi=True,
                    parked_access=parked_access, note_after_return=recovered['note'],
                    fresh_window=fresh, reads_ms=self.events)


def main():
    assert __debug__ and not os.environ.get('DISPLAY') and not os.environ.get('WAYLAND_DISPLAY')
    with GENTS.open('rb') as stream:
        assert hashlib.file_digest(stream, 'sha256').hexdigest() == PIN
    with ExitStack() as stack:
        node = Node()
        stack.callback(node.log.close)
        node.start(stack)
        provider = node.provider(stack)
        result = dict(gents=node.release, digest=PIN, caps=CAPS, denied=permissions(node.node),
                      qt=sp.check_output(['pkg-config', '--modversion', 'Qt6Widgets'], text=True).strip(),
                      weston=sp.check_output(['weston', '--version'], text=True).strip())
        stack.enter_context(running(['/usr/lib/at-spi-bus-launcher', '--launch-immediately']))
        wait_for(lambda: sp.run(['gdbus', 'call', '--session', '--dest', 'org.a11y.Bus', '--object-path',
                                '/org/a11y/bus', '--method', 'org.a11y.Bus.GetAddress'],
                               stderr=sp.DEVNULL, stdout=sp.DEVNULL).returncode == 0, 'private accessibility bus')
        stack.enter_context(running(['/usr/lib/at-spi2-registryd']))
        Atspi.init()
        stack.callback(Atspi.exit)
        name, conn = stack.enter_context(seat(WORK))
        for backend in ('xcb', 'wayland'):
            with ExitStack() as view_stack:
                trial = view_stack.enter_context(workspace(BIN, WORK, 12))
                view = View(trial, name, conn, backend, node)
                if backend == 'wayland':
                    view_stack.enter_context(running([
                        'weston', '--backend=x11', '--renderer=pixman', '--shell=kiosk-shell.so',
                        '--socket=cooperative', '--idle-time=0', '--no-config', f'--width={WIDTH}', f'--height={HEIGHT}',
                    ], env=dict(os.environ, DISPLAY=name)))
                    view.win = wait_for(view.locate, 'Weston window')
                    wait_for(lambda: (WORK / 'cooperative').exists(), 'Wayland socket')
                result[backend] = view.exercise(stack=view_stack, provider=provider)
                if backend == 'wayland':
                    kill(node.server)
                    view.keys('Alt_L', 't')
                    view.await_event('guest detached Node unavailable')
                    view.echo('offline')
                    view.shot('node')
                    assert view.provider.poll() is None
                    node.start(stack)
                    view.read('attach')
                    view.read('tools')
                    assert observe()['rows'] == result[backend]['atspi']['rows']
                    result['node_restart'] = 'Same identity and rows after node kill, PTY echo and explicit reattach'
            if backend == 'xcb':
                provider = node.provider(stack)
        (OUT / 'results.json').write_text(json.dumps(result, indent=2) + '\n')


if __name__ == '__main__':
    main()
