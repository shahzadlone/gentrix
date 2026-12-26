"""Real, WM-managed XTEST typing, speech and IME on unchanged workspace adapters."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess as sp
import sys
from time import monotonic, sleep

from companion import private

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'composed'))
from journey import (
    HOSTS, Desk, Editor, Surface, button, captures, click, engine, exchange,
    focus, layout, pinyin, process, reader, scan, speech_output, type_keys,
    wait_for, windows,
)
from acceptance import Host
from Xlib import X
from Xlib.error import BadWindow

# Distinct, harmless shell results: neither result is present in its command.
FIXTURES = [
    ('cedar', 'hao', '好', '1', '6', '7', 'x'),
    ('brook', 'ni', '你', 'space', '7', '9', 'y'),
]
PEER = 'willow'


def wm_clients(screen):
    clients = screen.root.get_full_property(screen.conn.intern_atom('_NET_CLIENT_LIST'), X.AnyPropertyType)
    if clients:
        for xid in clients.value:
            yield screen.conn.create_resource_object('window', xid)


def popup(screen):
    return [[g.x, g.y, g.width, g.height] for w, g in windows(screen)
            if w.get_attributes().override_redirect and 135 < g.width < 830 and 12 < g.height < 340]


def result_for(fixture):
    stem, _, han, _, a, b, final = fixture
    return f'{stem}{han}{int(a) * int(b)}{final}'


class ManagedDesk(Desk):
    def locate(self):
        if self.host.proc.poll() is not None:
            raise RuntimeError('workspace exited')
        if not self.admitted and os.environ['SEMANTIC_ADMIT'] == '1':
            for window, g in windows(self.screen):
                if (g.width, g.height) == (1344, 900) and window.get_attributes().override_redirect:
                    # Controlled WM admission for stages that normally bypass the manager.
                    window.unmap()
                    window.change_attributes(override_redirect=False)
                    window.map()
                    self.screen.conn.sync()
                    self.admitted = True
                    print('admitted override-redirect stage', flush=True)
                    break
        for window in wm_clients(self.screen):
            try:
                g = window.get_geometry()
                size = (g.width, g.height)
                if size not in self.sizes:
                    self.sizes.add(size)
                    print('managed client', size, window.get_wm_class(), window.get_wm_name(), flush=True)
                if (g.width, g.height) == (1343, 899):
                    # Chromium may cap the initial non-fullscreen size by one pixel.
                    window.configure(width=1344, height=900)
                    self.screen.conn.sync()
                    continue
                if (g.width, g.height) == (1344, 900) and window.get_attributes().map_state == X.IsViewable:
                    self.host.window = window
                    return True
            except BadWindow:
                continue
        return False

    @contextmanager
    def session(self, mode):
        with self.trial(mode):
            argv = [*self.argv, '--session', self.root, '--project', self.root]
            with sp.Popen(argv, stdin=sp.DEVNULL, stdout=sys.stderr) as proc:
                self.host = Host(self.screen, proc)
                self.sizes = set()
                self.admitted = False
                try:
                    wait_for(self.locate, 'managed workspace', 20)
                    wait_for(lambda: sum(self.screen.grab(264, 110, 1030, 600).convert('L').getextrema()) > 130,
                             'painted', 7)
                    self.owner = self.connect()
                    for i in range(2):
                        self.owner.wait_for(i, 'lab $')
                    click(self.screen, 1010, 332)
                    wait_for(self.host.owns_focus, 'click focus', 3)
                    wait_for(lambda: layout(self.root)['active'] == 1, 'peer pane', 3)
                    engine(False)
                    if os.environ['SEMANTIC_SLOW'] == '1':
                        sleep(0.6)
                        for key in PEER:
                            self.keys(key)
                            sleep(0.075)
                    else:
                        self.keys(*PEER)
                    try:
                        self.owner.wait_for(1, PEER)
                    except TimeoutError:
                        print('peer capture', captures(self.owner), flush=True)
                        raise
                    self.peer = self.owner.request('capture', 1)
                    assert self.peer.rstrip() == 'lab $ ' + PEER
                    focus(self, 0)
                    yield
                    click(self.screen, 1210, 78)
                    assert proc.wait(timeout=10) == 0
                finally:
                    if proc.poll() is None:
                        proc.kill()

    def move(self):
        before = captures(self.owner)
        self.screen.move(313, 135)
        sleep(0.05)
        button(self.screen, True)
        try:
            sleep(0.25)
            self.screen.move(1090, 452)
            sleep(0.2)
        finally:
            button(self.screen, False)
        wait_for(lambda: layout(self.root)['slots'] == [1, 0], 'drag swap', 5)
        focus(self, 0)
        return captures(self.owner) == before

    def keys(self, *keys):
        assert self.host.owns_focus()
        type_keys(self.screen, keys)

    def observe(self, tag, action, expected, delay=0.43):
        self.speech.read()
        self.sink.read()
        action()
        sleep(delay)
        words = list(speech_output(self.speech))
        sink = self.sink.read()
        print(tag, words, repr(sink), flush=True)
        return dict(orca=any(expected in w for w in words), sink=expected in sink,
                    peer=any(PEER in w for w in words) or PEER in sink,
                    utterances=len(words), dispatched=bool(sink))

    def bare(self, fixture, row):
        stem, ime, han, choose, *_ = fixture
        engine(False)
        self.keys(*'mist')
        sleep(0.25)
        row['selection'] = self.observe('host select', lambda: self.keys('Control_L+Shift_L+Left'), 'mist')
        self.keys(*stem)
        sleep(0.35)
        draft = self.owner.request('capture', 0).rstrip().splitlines()[-1]
        row['replacement'] = draft == 'lab $ ' + stem
        row['speech'] = self.observe('host reread', lambda: self.keys('KP_Up'), stem)
        row['engine'] = engine(True)
        self.keys(*ime)
        sleep(0.35)
        pending = self.owner.request('capture', 0).rstrip().splitlines()[-1]
        row['held'] = pending == draft
        row['raw'] = ime in pending and pending.replace(ime, '', 1) == draft
        row['popup'] = popup(self.screen)
        self.keys(choose)
        sleep(0.35)
        chosen = self.owner.request('capture', 0).rstrip().splitlines()[-1]
        row['chosen'] = han in chosen and chosen.replace(han, '', 1) == draft
        row['exact'] = chosen == 'lab $ ' + stem + han
        row['peer'] = self.owner.request('capture', 1) == self.peer
        print('direct', draft, pending, chosen, flush=True)
        engine(False)
        # Erase the measured line through the host, without executing it.
        assert chosen.startswith('lab $')
        self.keys(*(['Right'] * 5), *(['BackSpace'] * (len(chosen) - 4)))
        sleep(0.4)
        row['empty'] = self.owner.request('capture', 0).rstrip() == 'lab $'

    def handback(self, row):
        start = monotonic()
        try:
            wait_for(self.host.owns_focus, 'WM restored focus', 1)
            row['auto'] = True
        except TimeoutError:
            row['auto'] = False
            click(self.screen, 430 + layout(self.root)['slots'].index(0) * 560, 332)
            wait_for(self.host.owns_focus, 'manual click', 3)
        row['focus_ms'] = round((monotonic() - start) * 1000, 1)
        assert layout(self.root)['active'] == 0

    def assisted(self, fixture, row):
        stem, ime, han, choose, a, b, final = fixture
        command = f'echo {stem}{han}$(({a}*{b}))'
        expected = result_for(fixture)
        before, peer = captures(self.owner)
        assert peer == self.peer and before.rstrip().splitlines()[-1] == 'lab $'
        view = Field(self, 'Shell draft', '')
        with view.open():
            engine(False)
            assert view.take(*'echo', 'space', *'mist')['text'] == 'echo mist'
            row['selection'] = self.observe('select', lambda: view.press('Control_L+Shift_L+Left'), 'mist')
            row['range'] = view.node().selection() == [5, 9]
            row['replaced'] = view.take(*stem)['text'] == 'echo ' + stem
            row['reread'] = self.observe('read replacement', lambda: view.press('KP_Up'), 'echo ' + stem)
            row['word'] = self.observe('check replacement', lambda: view.press('Control_L+Shift_L+Left'), stem)
            view.take('End')
            row['engine'] = engine(True)
            cancelled = view.take('m', 'a')
            block = view.take('F6')
            cleared = view.take('Escape')
            row['cancel'] = (cancelled['pending'] and block['commands'] == ['blocked']
                             and not cleared['pending'] and cleared['text'] == 'echo ' + stem)
            row['no_popup'] = not popup(self.screen)
            observed = view.take(*ime)
            row['held'] = observed['pending'] and observed['text'] == 'echo ' + stem
            row['popup'] = popup(self.screen)
            row['field_x'] = view.x
            row['candidate_speech'] = self.observe('candidate navigation', lambda: view.press('Down', 'Up'), han)
            row['still_pending'] = exchange(view.proc, {})['pending'] and bool(popup(self.screen))
            chosen = view.take(choose)
            row['chosen'] = chosen['text'] == 'echo ' + stem + han and not chosen['pending']
            row['gone'] = not popup(self.screen)
            engine(False)
            view.take('Shift_L+4', 'Shift_L+9', 'Shift_L+9', a, 'Shift_L+8', b, 'Shift_L+0', 'Shift_L+0')
            packet = view.take('F6')
            print('stage', packet, flush=True)
            row['quiet'] = captures(self.owner) == [before, peer]
            state = layout(self.root)
            assert (row['quiet'] and state['active'] == 0 and self.parked(False)
                    and view.focused() and packet['focus'] and not packet['editable']
                    and packet['commands'] == ['stage'] and not packet['pending']
                    and packet['pane'] == 0 and packet['text'] == command == view.node().text)
            data = packet['text'].encode()
            assert self.owner.request('send', 0, data=data) == f'written {len(data)}\n'
            prefix = before.rstrip() + ' ' + command
            wait_for(lambda: self.owner.request('capture', 0).rstrip() == prefix, 'stage bytes', 4)
        self.handback(row)
        self.keys(final)
        wait_for(lambda: self.owner.request('capture', 0).rstrip() == prefix + final, 'first host key', 4)
        row['first'] = self.owner.request('capture', 1) == peer
        assert row['first']
        self.keys('Return')
        exact = prefix + final + '\n' + expected + '\nlab $'
        wait_for(lambda: self.owner.request('capture', 0).rstrip() == exact, 'shell result', 4)
        output, sibling = captures(self.owner)
        row['output'] = output.rstrip() == exact and sibling == peer
        sleep(0.32)
        row['host_output'] = self.observe('host output', lambda: self.keys('KP_Up', 'KP_Home'), expected)
        nodes, row['missing'] = scan(self.bus)
        row['host_at'] = any(expected in (node.text or '') for node in nodes.values())
        review = Field(self, 'Shell result', output.rstrip().splitlines()[-2])
        with review.open():
            row['review'] = self.observe('read result', lambda: review.press('KP_Up'), expected)
            row['selected_output'] = self.observe('select result', lambda: review.press('Home', 'Shift_L+End'), expected)
            row['review_at'] = review.node().text == expected
            lock = review.take('z', 'F6')
            row['locked'] = lock['commands'] == ['blocked'] and lock['text'] == expected
        row['return'] = {}
        self.handback(row['return'])
        row['stable'] = captures(self.owner) == [output, peer]


class Field(Editor):
    def __init__(self, desk, label, value):
        super().__init__(desk, 0, bool(value))
        self.label, self.value = label, value

    def node(self, focused=True):
        nodes, _ = scan(self.desk.bus)
        return next((n for n in nodes.values() if n.name == self.label and n.text is not None
                     and n.showing and (not focused or n.focused)), None)

    def focused(self):
        # JWM gives GTK's child proxy the keyboard, not the toplevel XID.
        return Host.owns_focus(self)

    def press(self, *keys):
        assert self.focused()
        type_keys(self.screen, keys)

    @contextmanager
    def open(self, view=False):
        state = layout(self.desk.root)
        assert state['active'] == 0 and not state['parked']
        x = 270 + 540 * state['slots'].index(0)
        request = dict(text=self.value, x=x, pane=0, name=self.label, review=self.readonly, view=view)
        with process([sys.executable, HERE / 'companion.py'], sys.stderr) as self.proc:
            xid = exchange(self.proc, request)
            self.window = self.screen.conn.create_resource_object('window', xid)
            wait_for(lambda: self.window in wm_clients(self.screen) and self.node(False), 'registered entry', 6)
            sleep(0.25)
            pos = self.screen.root.translate_coords(self.window, 0, 0)
            g = self.window.get_geometry()
            self.x = pos.x
            print('field', pos.x, pos.y, g.width, g.height, self.focused(), flush=True)
            click(self.screen, pos.x + g.width // 2, pos.y + g.height // 2)
            wait_for(self.focused, 'entry X focus', 3)
            wait_for(self.node, 'entry AT focus', 4)
            sleep(0.24)
            print('entry focus', self.window, self.screen.conn.get_input_focus().focus, flush=True)
            yield


def commit_preview():
    """Change only the lab engine on the session bus spawned by run.sh."""
    import dbus

    obj = dbus.SessionBus().get_object('org.fcitx.Fcitx5', '/controller')
    controller = dbus.Interface(obj, 'org.fcitx.Fcitx.Controller1')
    uri = 'fcitx://config/addon/pinyin'
    config, descriptions = controller.GetConfig(uri, timeout=4)
    option = next(item for _, options in descriptions for item in options if item[0] == 'PreeditMode')
    print('preedit options', option, flush=True)
    attrs = option[-1]
    index = next(k for k, label in attrs['EnumI18n'].items() if label == 'Commit preview')
    choice = attrs['Enum'][index]
    previous = config['PreeditMode']
    config['PreeditMode'] = choice
    controller.SetConfig(uri, config, timeout=4)
    observed, _ = controller.GetConfig(uri, timeout=4)
    print('modes', previous, observed['PreeditMode'], flush=True)
    assert observed['PreeditMode'] == choice
    return previous != choice


def preview_trial(desk, row):
    import dbus

    with desk.session('preview'):
        row['admitted'] = desk.admitted
        row['swapped'] = desk.move()
        base = captures(desk.owner)
        assert base[0].rstrip() == 'lab $' and base[1] == desk.peer
        field = Field(desk, 'Candidate draft', '')
        with field.open():
            assert engine(True)
            baseline = field.take(*'hao')
            row['initial'] = dict(phonetic=baseline['pending'] == 'hao', han=baseline['pending'] == '好')
            print('initial', baseline, flush=True)
            assert not field.take('Escape')['pending']
            row['changed_mode'] = commit_preview()
            assert engine(True)
            first = field.take(*'hao')
            row['pending'] = first['pending'] == '好' and not first['text']
            row['popup'] = popup(desk.screen)
            row['read_candidate'] = desk.observe('read preedit', lambda: field.press('F7'), '好')
            chosen = field.take('space')
            row['commit'] = chosen['text'] == '好' and not chosen['pending']
            other = field.take('n', 'i')
            row['alternative'] = other['pending'] == '你' and other['text'] == '好'
            row['read_other'] = desk.observe('read other', lambda: field.press('F7'), '你')
            cancelled = field.take('Escape')
            row['cancel'] = cancelled['text'] == '好' and not cancelled['pending']
            field.take(*'hao')
            second = field.take('Down')
            print('candidates', first, other, second, flush=True)
            row['next'] = bool(second['pending']) and second['pending'] != first['pending'] and second['text'] == '好'
            row['next_speech'] = desk.observe('read next', lambda: field.press('F7'), second['pending'] or 'absent')
            selected = field.take('space')
            print('choice', selected, flush=True)
            row['requests'] = selected['requests']
            row['next_match'] = bool(second['pending']) and selected['text'] == '好' + second['pending'] and not selected['pending']
            row['different'] = selected['text'].startswith('好') and selected['text'] not in ('好', '好好')
            row['second_han'] = selected['text'] == '好浩'
            engine(False)
        desk.handback(row)
        assert captures(desk.owner) == base
        # Fixed shell fixture, independent of preview success. Only the host supplies x and Return.
        command = 'echo cedarA$((6*7))x; echo cedar好$((6*7))'
        data = command.encode()
        assert desk.owner.request('send', 0, data=data) == f'written {len(data)}\n'
        prefix = 'lab $ ' + command
        wait_for(lambda: desk.owner.request('capture', 0).rstrip() == prefix, 'fixture', 4)
        desk.keys('x')
        wait_for(lambda: desk.owner.request('capture', 0).rstrip() == prefix + 'x', 'first host key', 4)
        desk.keys('Return')
        expected = prefix + 'x\ncedarA42x\ncedar好42x\nlab $'
        wait_for(lambda: desk.owner.request('capture', 0).rstrip() == expected, 'shell result', 4)
        after = captures(desk.owner)
        assert after[1] == base[1]
        lines = after[0].splitlines()
        for key, text, view in [('ascii', lines[1], False), ('mixed', lines[2], False), ('view', lines[2], True)]:
            result = Field(desk, 'Shell result', text)
            item = row[key] = {}
            desk.speech.read()
            desk.sink.read()
            with result.open(view):
                sleep(0.3)
                words = list(speech_output(desk.speech))
                sink = desk.sink.read()
                print('focus', key, words, repr(sink), flush=True)
                item['focus'] = dict(orca=any(text in w for w in words), sink=text in sink,
                                     peer=any(PEER in w for w in words) or PEER in sink)
                item['truncated'] = text[:-1] in words and not item['focus']['orca']
                node = result.node()
                item['whole'] = node.text == text
                for offset in (0, len(text) - 1):
                    value, start, end = node.reader.GetStringAtOffset(offset, dbus.UInt32(3), timeout=2)
                    print('line', key, offset, value, start, end, flush=True)
                    item['start' if not offset else 'end'] = dict(
                        full=value == text, short=value == text[:-1], span=[int(start), int(end)])
                item['read'] = desk.observe('F7', lambda: result.press('F7'), text)
                state = exchange(result.proc, {})
                item['requested'] = state['requests'] == 1 and state['focus'] and state['text'] == text
            desk.handback(item)
        row['stable'] = captures(desk.owner) == after


def main(args):
    root = Path.cwd()
    if not private() or root.name not in HOSTS or root.name != args[-1]:
        sys.exit('Use run.sh only')
    (plugin,) = Path(os.environ['ACCESS_PREFIX']).glob('lib/gtk-3.0/*/immodules/im-fcitx5.so')
    with open('gtk.cache', 'wb') as cache:
        sp.run(['gtk-query-immodules-3.0', plugin], stdout=cache, check=True)
    os.environ['GTK_IM_MODULE_FILE'] = str(root / 'gtk.cache')
    screen = Surface()
    row = dict(name=root.name)
    try:
        with sp.Popen([os.environ['JWM'], '-f', root / '.jwmrc'], stdin=sp.DEVNULL) as wm:
            try:
                check = screen.conn.intern_atom('_NET_SUPPORTING_WM_CHECK')
                wait_for(lambda: screen.root.get_full_property(check, X.AnyPropertyType), 'JWM', 5)
                with reader(root) as (bus, speech), pinyin(sys.stderr), open('dispatches') as sink:
                    assert 'Screen reader on.' in list(speech_output(speech))
                    desk = ManagedDesk(args, screen, bus, speech)
                    desk.sink = sink
                    if os.environ['SEMANTIC_ARM'] == 'preview':
                        row['preview'] = {}
                        preview_trial(desk, row['preview'])
                        assert wm.poll() is None
                        return
                    for mode, task in [('direct', desk.bare), ('assisted', desk.assisted)]:
                        group = row[mode] = {}
                        with desk.session(mode):
                            group['admitted'] = desk.admitted
                            group['slow_peer'] = os.environ['SEMANTIC_SLOW'] == '1'
                            for phase, fixture in zip(('before', 'after'), FIXTURES):
                                if phase == 'after':
                                    group['swap'] = desk.move()
                                sample = group[phase] = {}
                                task(fixture, sample)
                    assert wm.poll() is None
            finally:
                wm.terminate()
    finally:
        screen.conn.close()
        (Path(args[-2]) / (root.name + '.json')).write_text(json.dumps(row) + '\n')


if __name__ == '__main__':
    main(sys.argv[1:])
