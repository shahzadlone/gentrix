"""Compare current-focus validation with observed focus continuity, on the same live desk."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess as sp
import sys
from time import sleep
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'semantic'))
from drive import (
    HOSTS, PEER, Field, ManagedDesk, Surface, captures, click, engine, exchange,
    focus, layout, pinyin, popup, private, reader, scan, speech_output, wait_for,
)
from adaptation.access.observer import retained
from journey import panes
from Xlib import X, display, protocol


def visible(desk):
    return [s.rstrip() for s in captures(desk.owner)]


def switch(desk, peer):
    click(desk.screen, 1010 if peer else 430, 332)
    wait_for(lambda: desk.host.owns_focus() and layout(desk.root)['active'] == peer,
             'host and pane focus', 4)


def restore(field):
    # The full-size stage covers the field. Ask JWM to activate it like a task switcher.
    screen = field.screen
    screen.root.send_event(protocol.event.ClientMessage(
        window=field.window, client_type=screen.conn.intern_atom('_NET_ACTIVE_WINDOW'),
        data=(32, [2, X.CurrentTime, 0, 0, 0])),
        event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
    screen.conn.sync()
    wait_for(field.focused, 'companion reactivation', 4)
    wait_for(field.node, 'AT focus reactivation', 4)


@contextmanager
def continuity(field):
    # Observe focus events separately, without changing the host's or GTK's event mask.
    conn = display.Display()
    try:
        window = conn.create_resource_object('window', field.window.id)
        window.change_attributes(event_mask=X.FocusChangeMask)
        conn.sync()
        assert field.focused()
        revoked = False

        def stage(packet):
            nonlocal revoked
            conn.sync()
            while conn.pending_events():
                event = conn.next_event()
                if event.type == X.FocusOut and event.detail != X.NotifyInferior:
                    revoked = True
            return 'revoked' if revoked else field.stage(packet)

        yield stage
    finally:
        conn.close()


def direct(desk, row, target):
    desk.keys(*'oak')
    desk.owner.wait_for(0, 'lab $ oak')
    start = visible(desk)
    row['pinyin'] = engine(True)
    desk.keys(*'ni')
    sleep(0.35)
    pending = visible(desk)
    row['held'] = pending == start
    row['raw'] = pending == [start[0] + 'ni', start[1]]
    row['popup'] = bool(popup(desk.screen))
    # This is a pane change *inside* one native window, not an X focus change.
    focus(desk, target)
    row['popup_after'] = bool(popup(desk.screen))
    desk.keys('1')
    sleep(0.4)
    after = visible(desk)
    row['source_ni'] = after[0] == start[0] + '你'
    row['target_ni'] = after[1] == start[1] + '你'
    row['digit'] = after[target] == pending[target] + '1'
    row['source_stable'] = pending[0] == after[0]
    row['unchanged'] = pending == after
    engine(False)
    desk.keys('z')
    sleep(0.4)
    final = visible(desk)
    print('host switch', start, pending, after, final, flush=True)
    row['first'] = final[target] == after[target] + 'z' and final[1-target] == after[1-target]
    nodes, row['missing'] = scan(desk.bus)
    row['at'] = any(final[target][6:] in (node.text or '') for node in nodes.values())
    row['read'] = desk.observe('host line', lambda: desk.keys('KP_Up'), final[target][6:])


def interruption(desk, row):
    base = visible(desk)
    field = Field(desk, 'Interrupted draft', '')
    with field.open():
        engine(False)
        assert field.take(*'birch')['text'] == 'birch'
        addresses = {addr for addr, n in scan(desk.bus)[0].items()
                     if n.focused and n.text == 'birch' and n.name == field.label}
        row['handles'] = len(addresses)
        row['engine'] = engine(True)
        packet = field.take(*'ni')
        row['held'] = packet['pending'] and packet['text'] == 'birch' and bool(popup(desk.screen))
        row['blocked'] = field.take('F6')['commands'] == ['blocked']
        switch(desk, 1)
        sleep(0.25)
        packet = exchange(field.proc, {})
        print('blur', packet, flush=True)
        row['lost_focus'] = not packet['focus'] and not field.focused()
        row['pending'] = packet['pending']
        row['unchanged'] = packet['text'] == 'birch'
        row['auto_commit'] = packet['text'] == 'birch你'
        row['literal'] = packet['text'] == 'birchni'
        row['popup_after'] = bool(popup(desk.screen))
        node = field.node(False)
        row['readable'] = node is not None and node.text == packet['text']
        row['at_focus'] = node is not None and node.focused
        engine(False)
        desk.keys('y')
        desk.owner.wait_for(1, base[1] + 'y')
        row['routing'] = visible(desk) == [base[0], base[1] + 'y']
        switch(desk, 0)
        restore(field)
        back = exchange(field.proc, {})
        row['resumed'] = back['pending']
        row['retained'] = back['text'] == packet['text'] == field.node().text
        row['read'] = desk.observe('back to draft', lambda: field.press('KP_Up'), 'birch')
        engine(False)
    desk.handback(row)
    row['retired'] = retained(desk.bus, addresses, ('birch',))['unavailable'] == len(addresses) == 1
    row['quiet'] = visible(desk) == [base[0], base[1] + 'y']


def race(desk, row, guarded):
    before = visible(desk)
    shells = [p['SHELL'] for p in panes(desk.owner)]
    field = Field(desk, 'Queued draft', '')
    field.expected = 'cedar'
    with field.open(), continuity(field) as checked:
        engine(False)
        assert field.take(*field.expected)['text'] == field.expected
        packet = field.take('F6')
        assert packet['commands'] == ['stage'] and not packet['editable'] and packet['focus']
        switch(desk, 1)
        row['away'] = field.stage(packet)
        desk.keys('z')
        desk.owner.wait_for(1, PEER + 'z')
        desk.park(True)
        row['asleep'] = field.stage(packet)
        desk.keys('q')
        desk.park(False)
        switch(desk, 0)
        restore(field)
        row['same_shells'] = shells == [p['SHELL'] for p in panes(desk.owner)]
        expected = [before[0], before[1] + 'z']
        row['quiet'] = visible(desk) == expected
        row['restored'] = field.node().text == field.expected and field.focused()
        stage = checked if guarded else field.stage
        row['decision'] = stage(packet)
        row['duplicate'] = stage(packet)
        sleep(0.35)
        actual = visible(desk)
        row['stale'] = actual == [before[0] + ' cedar', expected[1]]
        row['untouched'] = actual == expected
        print('late delivery', row, actual, flush=True)
    desk.handback(row)


def fresh(desk, row):
    before = visible(desk)
    field = Field(desk, 'Fresh draft', '')
    field.expected = 'echo pine好'
    with field.open(), continuity(field) as checked:
        engine(False)
        assert field.take(*'echo', 'space', *'mist')['text'] == 'echo mist'
        row['selection'] = field.node().select('mist', 0, 4)['verified']
        row['replace'] = field.take(*'pine')['text'] == 'echo pine'
        row['pinyin'] = engine(True)
        packet = field.take(*'hao')
        row['pending'] = packet['pending'] and bool(popup(desk.screen)) and packet['text'] == 'echo pine'
        packet = field.take('space')
        row['commit'] = not packet['pending'] and packet['text'] == field.expected == field.node().text
        engine(False)
        row['decision'] = checked(field.take('F6'))
        if row['decision'] != 'written':
            return
        desk.owner.wait_for(0, field.expected)
    desk.handback(row)
    desk.keys('x')
    draft = 'lab $ ' + field.expected + 'x'
    desk.owner.wait_for(0, draft)
    row['first'] = visible(desk) == [draft, before[1]]
    assert row['first']
    desk.keys('Return')
    expected = 'pine好x'
    desk.owner.wait_for(0, '\n' + expected + '\nlab $')
    after = visible(desk)
    row['result'] = after == [draft + '\n' + expected + '\nlab $', before[1]]
    assert row['result']
    # Read the measured shell result, not a hardcoded announcement.
    value = after[0].splitlines()[1]
    nodes, row['missing'] = scan(desk.bus)
    row['host_at'] = any(value in (node.text or '') for node in nodes.values())
    review = Field(desk, 'Shell result', value)
    with review.open():
        row['at'] = review.node().text == value
        row['speech'] = desk.observe('select result', lambda: review.press('Home', 'Shift_L+End'), value)
        row['range'] = review.node().selection() == [0, len(value)]
        frozen = review.take('a', 'F6')
        row['locked'] = frozen['commands'] == ['blocked'] and frozen['text'] == value
    desk.handback(row.setdefault('review', {}))
    row['stable'] = visible(desk) == after


def main(args):
    root = Path.cwd()
    if not private() or root.name not in HOSTS or root.name != args[-1]:
        sys.exit('Use run.sh only')
    (plugin,) = Path(os.environ['ACCESS_PREFIX']).glob('lib/gtk-3.0/*/immodules/im-fcitx5.so')
    with open('gtk.cache', 'wb') as cache:
        sp.run(['gtk-query-immodules-3.0', plugin], stdout=cache, check=True)
    os.environ['GTK_IM_MODULE_FILE'] = str(root / 'gtk.cache')
    screen = Surface()
    rows = {}
    try:
        with sp.Popen([os.environ['JWM'], '-f', root / '.jwmrc'], stdin=sp.DEVNULL) as wm:
            try:
                check = screen.conn.intern_atom('_NET_SUPPORTING_WM_CHECK')
                wait_for(lambda: screen.root.get_full_property(check, X.AnyPropertyType), 'JWM', 5)
                with reader(root) as (bus, speech), pinyin(sys.stderr), open('dispatches') as sink:
                    assert 'Screen reader on.' in list(speech_output(speech))
                    desk = ManagedDesk(args, screen, bus, speech)
                    desk.sink = sink
                    modes = ('stay',) if os.environ['SEMANTIC_ARM'] == 'stay' else ('direct', 'snapshot', 'guarded')
                    for mode in modes:
                        row = rows[mode] = {'phase': 'open'}
                        try:
                            with desk.session(mode):
                                row['admitted'] = desk.admitted
                                if mode in ('direct', 'stay'):
                                    row['phase'] = 'switch'
                                    direct(desk, row, int(mode == 'direct'))
                                else:
                                    row['phase'] = 'queue'
                                    race(desk, row, mode == 'guarded')
                                    if mode == 'guarded' and row['untouched']:
                                        row['phase'] = 'interrupt'
                                        interruption(desk, row.setdefault('ime', {}))
                                        row['phase'] = 'fresh'
                                        fresh(desk, row.setdefault('fresh', {}))
                                row['phase'] = 'close'
                            row['phase'] = 'done'
                        except (TimeoutError, AssertionError) as exc:
                            traceback.print_exc()
                            row['failure'] = type(exc).__name__
                        assert wm.poll() is None
            finally:
                wm.terminate()
    finally:
        screen.conn.close()
        (Path(args[-2]) / (root.name + '.json')).write_text(json.dumps(rows) + '\n')


if __name__ == '__main__':
    main(sys.argv[1:])
