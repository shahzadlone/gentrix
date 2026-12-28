"""Unaltered Gentrix window, real private Orca, Fcitx and keeper; no host seat."""

import json
import os
from pathlib import Path
import sys
from time import sleep
from types import SimpleNamespace

import dbus
from PIL import Image
from Xlib import X
from Xlib.ext import xtest

LAB = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(LAB / d) for d in ('workbench', 'desktop', 'desktop/matrix', 'desktop/integrated')]
from journey import workspace, wait_for
from window_trial import seat
from boundaries.editing.measure_editing import reader
from effects.study import pinyin, remote, windows
from adaptation.access.observer import scan, Signals, tally, read_node, retained, prop
from engineering.input.controls import layout, physical
from input.probe import type_keys, service_process
from next.qt.reader import speech_output
from compositor import changed, compare


def open_source(t):
    c = t.start(bare=True)
    c.act('register')
    files = c.act('launch', host='home', tool='files')['panes'][1]
    pane = c.act('open', pane=files['id'], pin=files['pin'])['panes'][2]
    assert pane['rows'][1][0] == 'Maple Pass'
    return c, pane['id']


def preview():
    # Same session-local option as engineering/semantic, not a desktop preference.
    obj = dbus.SessionBus().get_object('org.fcitx.Fcitx5', '/controller')
    controller = dbus.Interface(obj, 'org.fcitx.Fcitx.Controller1')
    uri = 'fcitx://config/addon/pinyin'
    cfg, schema = controller.GetConfig(uri, timeout=4)
    options = next(opt[-1] for _, group in schema for opt in group if opt[0] == 'PreeditMode')
    index = next(k for k, label in options['EnumI18n'].items() if label == 'Commit preview')
    old = str(cfg['PreeditMode'])
    cfg['PreeditMode'] = options['Enum'][index]
    controller.SetConfig(uri, cfg, timeout=4)
    actual, _ = controller.GetConfig(uri, timeout=4)
    assert actual['PreeditMode'] == cfg['PreeditMode'] != old
    return [old, str(actual['PreeditMode'])]


def assist(t, c, screen, bus, speech, sink, out):
    conn, root = screen.conn, screen.root
    win = wait_for(lambda: next((w for w, g in windows(screen) if g.width > 800), None), 'workbench')
    win.configure(x=0, y=0, width=1360, height=880)
    win.set_input_focus(X.RevertToParent, X.CurrentTime)
    conn.sync()
    signals = Signals()
    sleep(.7)

    def keys(*combos):
        assert conn.get_input_focus().focus == win
        type_keys(screen, combos)

    def observe(*combos):
        sleep(.25)
        speech.read()
        sink.read()
        keys(*combos)
        sleep(.52)
        return dict(orca=list(speech_output(speech)), dispatched=sink.read().splitlines())

    def image(name=None):
        raw = root.get_image(0, 0, 1360, 880, X.ZPixmap, 0xffffffff)
        frame = Image.frombytes('RGB', (1360, 880), raw.data, 'raw', 'BGRX')
        if name:
            frame.save(out / 'images' / (name + '.webp'), lossless=True)
        return frame

    def popup():
        return [[g.x, g.y, g.width, g.height] for w, g in windows(screen)
                if w.get_attributes().override_redirect and 135 < g.width < 830 and 12 < g.height < 340]

    def engine(on):
        remote('-s', 'pinyin') if on else remote('-c')
        sleep(.18)
        assert (remote('-n') == 'pinyin') == on

    engine(False)
    keys('Control_L+j')
    signals.drain()
    row_read = observe('Down')
    assert c.state()['panes'][2]['selected'] == 1
    nodes, missing = scan(bus)
    cells = {a: n for a, n in nodes.items() if n.name == 'Maple Pass' and n.showing}
    assert cells
    data = dict(nodes=len(nodes), missing=missing, row_read=row_read,
                cells=[dict(role=n.role, selected=n.selected, focused=n.focused) for n in cells.values()],
                row_events=tally(signals.drain(), cells),
                focus_roles=[n.role for n in nodes.values() if n.focused])
    draft, = [a for a, n in nodes.items() if n.name == 'Command draft']
    grid, = [a for a, n in nodes.items() if n.name == 'Shell screen']

    def node(a):
        return read_node(bus, a)

    def text(a=draft):
        return node(a).text

    def expect(a, value):
        wait_for(lambda: text(a) == value, 'text: ' + value)

    def transfer():
        keys('Control_L+j')
        sleep(.2)
        keys('Control_L+f')
        sleep(.25)
        candidates, _ = scan(bus)
        addr, = [a for a, n in candidates.items() if n.name == 'Filter this pane' and n.focused]
        return addr

    keys('Control_L+l')
    wait_for(lambda: node(draft).focused, 'draft focus')
    initial = c.state()['panes'][0]['text']
    keys(*'cedar')
    expect(draft, 'cedar')
    data['draft'] = dict(role=node(draft).role, editable=node(draft).editable,
                         events=tally(signals.drain(), [draft]), reads=[observe('KP_Up') for _ in range(3)],
                         select=observe('Home', 'Shift_L+End'), selection=node(draft).selection())
    keys('BackSpace')
    expect(draft, '')
    for name, variant, code, sym, strokes, labels in [
        ('us', '', 29, ord('y'), [(29,)], ['y']),
        ('de', '', 29, ord('z'), [(29,), (108, 26)], ['z', 'altgr']),
        ('us', 'intl', 48, 0xfe51, [(48,), (26,)], ['dead', 'accent']),
    ]:
        layout(screen, name, variant, code, sym)
        for combo, label in zip(strokes, labels, strict=True):
            physical(screen, *combo)
            sleep(.18)
            data.setdefault('layout', {})[label] = text()
    layout(screen, 'us', '', 29, ord('y'))
    keys('Control_L+a', *'echo', 'space', *'oak')
    stem = 'echo oak'
    expect(draft, stem)
    engine(True)
    sleep(.25)
    baseline = image()
    signals.drain()
    keys('m', 'a')
    sleep(.35)
    pending = popup()
    assert pending and text() == stem
    pend_image = image()
    keys('Escape')
    sleep(.3)
    assert not popup() and text() == stem
    data['cancel'] = dict(candidate=pending, changed=changed(baseline, pend_image),
                          after=changed(baseline, image()), text=text(), events=tally(signals.drain(), [draft]))
    keys(*'hao')
    sleep(.36)
    assert text() == stem and popup()
    x, y, w, h = popup()[0]
    menu = (x, y, x + w, y + h)
    first = image().crop(menu)
    data['candidate'] = dict(before=text(), rect=popup(), down=observe('Down'))
    data['candidate']['down_pixels'] = changed(first, image().crop(menu))
    data['candidate']['up'] = observe('Up')
    data['candidate']['up_pixels'] = changed(first, image().crop(menu))
    assert popup() and text() == stem
    active, _ = scan(bus)
    data['candidate']['at'] = [n.role for n in active.values() if '好' in n.name or '好' in (n.text or '')]
    image('pinyin')
    signals.drain()
    keys('space')
    expect(draft, stem + '好')
    sleep(.3)
    assert not popup()
    engine(False)
    data['commit'] = dict(text=text(), events=tally(signals.drain(), [draft]), quiet=c.state()['panes'][0]['text'] == initial)
    assert data['commit']['quiet'] and t.inventory()[0].split()[4] == 'free'
    keys('Control_L+Shift_L+t')
    wait_for(lambda: t.inventory()[0].split()[4] == 'held', 'writer')
    sleep(.24)
    assert text() == stem + '好'
    signals.drain()
    keys('Return')
    wait_for(lambda: '\noak好\n' in c.state()['panes'][0]['text'], 'exact shell output')
    sleep(.44)
    surface = node(grid)
    assert '\noak好\n' in surface.text
    pos = surface.text.index('\noak好\n') + 1
    rect = list(map(int, surface.reader.GetCharacterExtents(pos + 3, 0)))
    data['output'] = dict(role=surface.role, editable=surface.editable, events=tally(signals.drain(), [grid]),
                          line=surface.text[pos:pos + 4], rect=rect, offset=pos + 3,
                          hit=int(surface.reader.GetOffsetAtPoint(rect[0] + 1, rect[1] + 1, 0)))
    before = image()
    data['output']['selection'] = surface.select('\noak好\n', 1, 5)
    sleep(.3)
    x, y, w, h = rect
    line_box = (220, y, x + w, y + h)
    data['output']['selected_pixels'] = changed(before.crop(line_box), image('output').crop(line_box))
    data['output']['range_events'] = tally(signals.drain(), [grid])
    data['output']['review'] = observe('KP_Up')
    xtest.fake_input(conn, X.MotionNotify, x=x + 1, y=y + 1)
    xtest.fake_input(conn, X.ButtonPress, 1)
    xtest.fake_input(conn, X.ButtonRelease, 1)
    conn.sync()
    sleep(.32)
    data['output']['clicked_focus'] = node(grid).focused
    data['output']['clicked_review'] = observe('KP_Up')
    keys('Control_L+Shift_L+t')
    wait_for(lambda: t.inventory()[0].split()[4] == 'free', 'release')
    # Place a supplementary character before an ASCII marker, then ask the
    # external bridge where that marker starts. Do not slice through a surrogate.
    grant = c.act('take')['grant']
    c.act('send', grant=grant, text=r"printf '\U0001d54f:e\u0301:\u754c:END\n'")
    c.act('release', grant=grant)
    wait_for(lambda: '𝕏:é:界:END' in (text(grid) or ''), 'mixed shell line')
    mixed = node(grid)
    off = mixed.text.rindex('END')
    units = len(mixed.text[:off].encode('utf-16-le')) // 2
    data['index'] = dict(line=mixed.text.splitlines()[-2], scalar=off, units=units,
                         scalar_read=str(mixed.reader.GetText(off, off + 3, timeout=1)),
                         units_read=str(mixed.reader.GetText(units, units + 3, timeout=1)),
                         length=len(mixed.text), count=int(prop(mixed.obj, 'Text', 'CharacterCount')))
    # Keep the destination field and source independent; never submit either.
    settled = c.state()['panes'][0]['text']
    switches = {}
    for case in ('stay', 'transfer', 'cancel', 'preview'):
        if case == 'preview':
            data['modes'] = preview()
        filt = transfer()
        keys('Control_L+a', *'peer')
        expect(filt, 'peer')
        keys('Control_L+l')
        wait_for(lambda: node(draft).focused, 'source')
        keys('Control_L+a', *'oak')
        expect(draft, 'oak')
        engine(True)
        keys('n', 'i')
        sleep(.32)
        assert popup() and text() == 'oak'
        if case == 'cancel':
            keys('Escape')
            sleep(.18)
            assert not popup()
        signals.drain()
        if case != 'stay':
            assert transfer() == filt
        target = filt if case != 'stay' else draft
        row = dict(pending=bool(popup()), draft=text(), filter=text(filt), focused=node(target).name,
                   focus_events=tally(signals.drain(), [target]))
        keys('1')
        sleep(.25)
        engine(False)
        keys('End', 'z')
        sleep(.22)
        row.update(final_draft=text(), final_filter=text(filt), quiet=c.state()['panes'][0]['text'] == settled)
        assert row['quiet'] and text(target).endswith('z') and not text(filt if target == draft else draft).endswith('z')
        switches[case] = row
        print(case, row)
        if case == 'transfer':
            image('transfer')
    data['switches'] = switches
    keys('Control_L+l')
    wait_for(lambda: node(draft).focused, 'draft before park')
    keys('Control_L+a', *'oak')
    expect(draft, 'oak')
    engine(True)
    keys('n', 'i')
    sleep(.32)
    assert popup() and text() == 'oak'
    keys('Control_L+p')
    wait_for(lambda: c.state()['parked'], 'park')
    sleep(.35)
    hidden, stale = scan(bus)
    data['park'] = dict(missing=stale, old=retained(bus, [grid, draft, filt, *cells], ['oak你', 'Maple Pass']),
                        draft=text(), popup=popup(),
                        exposed=[n.role for n in hidden.values() if n.contains('Maple Pass') or 'oak' in (n.text or '')],
                        visible=[n.role for n in hidden.values() if n.showing and (n.contains('Maple Pass') or 'oak' in (n.text or ''))])
    keys('Control_L+p')
    wait_for(lambda: not c.state()['parked'], 'recover')
    sleep(.48)
    restored, _ = scan(bus)
    data['park']['recovered'] = any(n.showing and '\noak好\n' in (n.text or '') for n in restored.values())
    data['park'].update(after=text(), quiet=c.state()['panes'][0]['text'] == settled,
                        writer=t.inventory()[0].split()[4])
    assert data['park']['quiet'] and data['park']['recovered']
    # Transfer top-level X focus too, with a live writer and unfinished preedit.
    # A second real client connects to the same session; it must not gain control.
    keys('Control_L+l')
    wait_for(lambda: node(draft).focused, 'draft recovered')
    engine(False)
    keys('Control_L+a', *'echo', 'space', *'fir')
    expect(draft, 'echo fir')
    keys('Control_L+Shift_L+t')
    wait_for(lambda: t.inventory()[0].split()[4] == 'held', 'writer before external focus loss')
    engine(True)
    keys('h', 'a', 'o')
    sleep(.35)
    assert popup() and text() == 'echo fir'
    with service_process(t.bin / 'window', t.root / 'workspace'):
        second = wait_for(lambda: next((w for w, g in windows(screen) if g.width > 800 and w != win), None),
                          'second Gentrix window')
        second.set_input_focus(X.RevertToParent, X.CurrentTime)
        conn.sync()
        wait_for(lambda: t.inventory()[0].split()[4] == 'free', 'release on focus loss')
        sleep(.45)
        assert conn.get_input_focus().focus == second
        type_keys(screen, ['Control_L+l'])
        sleep(.3)
        engine(False)
        both, _ = scan(bus)
        peer, = [a for a, n in both.items() if n.name == 'Command draft' and a != draft and n.focused]
        assert text(peer) == ''
        type_keys(screen, ['z'])
        expect(peer, 'z')
        data['handoff'] = dict(source=text(), destination=text(peer), popup=popup(), source_focus=node(draft).focused,
                               writer=t.inventory()[0].split()[4])
        win.set_input_focus(X.RevertToParent, X.CurrentTime)
        conn.sync()
        sleep(.35)
        assert conn.get_input_focus().focus == win
        data['handoff'].update(quiet=c.state()['panes'][0]['text'] == settled, returned=text(),
                               returned_writer=t.inventory()[0].split()[4])
    assert data['handoff']['quiet'] and data['handoff']['returned_writer'] == 'free'
    return data


def interaction(binary, out):
    home = Path.cwd()
    prefix = os.environ['ACCESS_PREFIX']
    with seat(home) as (name, conn):
        os.environ.update(DISPLAY=name, BRLAPI_HOST=name, XDG_SESSION_TYPE='x11', GDK_BACKEND='x11',
                          QT_QPA_PLATFORM='xcb', QT_LINUX_ACCESSIBILITY_ALWAYS_ON='1', LIBGL_ALWAYS_SOFTWARE='1',
                          QT_IM_MODULE='fcitx', XMODIFIERS='@im=fcitx', QT_PLUGIN_PATH=prefix + '/lib/qt6/plugins',
                          FCITX_ADDON_DIRS=prefix + '/lib/fcitx5', XDG_DATA_DIRS=prefix + '/share:/usr/share')
        screen = SimpleNamespace(conn=conn, root=conn.screen().root)
        with reader(home) as (bus, speech), pinyin(sys.stderr), open('dispatches') as sink, workspace(binary, home, 5) as t:
            assert 'Screen reader on.' in list(speech_output(speech))
            c, _ = open_source(t)
            with service_process(t.bin / 'window', t.root / 'workspace'):
                return assist(t, c, screen, bus, speech, sink, out)


if __name__ == '__main__':
    if not __debug__ or Path.cwd() != Path.home() or Path(os.environ['XDG_RUNTIME_DIR']) != Path.cwd() or any(
            k in os.environ for k in ('DISPLAY', 'WAYLAND_DISPLAY', 'AT_SPI_BUS_ADDRESS')):
        sys.exit('use run.sh with a fresh private seat')
    binary, out = map(Path, sys.argv[1:])
    graphics = compare(binary, out, open_source)
    result = dict(access=interaction(binary, out), graphics=graphics)
    (out / 'results.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
