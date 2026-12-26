"""Where did a key start? Transfer focus *during* a press or after release."""

from contextlib import ExitStack
import os
from select import select
from time import monotonic, sleep

from fixture import (ERRORS, HOSTS, Pair, Surface, X, XK, arguments, command,
                     failure, hidden, inject, ms, paint, process, receipt, record, view,
                     wait_for, xtest)

BOUNDARY = bool(os.getenv('GENTRIX_RETURN_BOUNDARY'))
MODES = ('cross', 'clean') if BOUNDARY else ('held', 'released', 'immediate', 'delay', 'frame')


def events(conn, origin, code):
    pressed = released = 0
    while conn.pending_events():
        e = conn.next_event()
        if e.type in (X.KeyPress, X.KeyRelease) and e.window == origin:
            assert e.detail == code
            pressed += int(e.type == X.KeyPress)
            released += int(e.type == X.KeyRelease)
    return pressed, released


def observe(stage):
    fd = stage.proc.stdout.fileno()
    deadline = monotonic() + .1
    data = b''
    while select([fd], [], [], max(0, deadline - monotonic()))[0]:
        chunk = os.read(fd, 4096)
        assert chunk and len(data) < 4096
        data += chunk
    return data


def repeat(stage, pair, row):
    # Two *intentional*, consecutive presses after the boundary. No debounce.
    row['step'] = 'repeat'
    inject(stage, 'a', 20)
    inject(stage, 'a', 20)
    data = observe(stage)
    row['repeat_count'] = data.count(b'text a\n')
    row['repeat'] = data == b'text a\ntext a\n'
    assert row['repeat']
    for event in data.decode().splitlines():
        stage.m.input(event)
    assert pair.shells.wait_for(0, 'echo draftaa\n') == pair.draft.replace(
        'echo draft\n', 'echo draftaa\n')
    receipt(stage, row, 'BackSpace', 'backspace')
    receipt(stage, row, 'BackSpace', 'backspace')
    assert pair.shells.wait_for(0, 'echo draft\n') == pair.draft
    row['restored'] = True


def transfer(stage, origin, row, pair):
    host = stage.host
    mode = row['mode']
    key = row['key']
    conn = stage.s.conn
    code = conn.keysym_to_keycode(XK.string_to_keysym(key))
    row['step'] = 'map'
    host.window.map()
    wait_for(lambda: host.window.get_attributes().map_state == X.IsViewable, 'map', 5)
    paint(stage, row)
    origin.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    conn.sync()
    assert conn.get_input_focus().focus == origin
    assert events(conn, origin, code) == (0, 0)
    assert not select([stage.proc.stdout], [], [], 0)[0]
    row['step'] = 'transfer'
    if mode in ('held', 'released', 'cross', 'clean'):
        # Confirm the X server delivered this press to the other window.
        # Release is guaranteed even if the target never takes focus.
        xtest.fake_input(conn, X.KeyPress, code)
        conn.sync()
        try:
            assert events(conn, origin, code) == (1, 0)
            row['origin_press'] = True
            if BOUNDARY:
                assert conn.query_keymap()[code // 8] & (1 << (code % 8))
            if mode in ('held', 'cross'):
                host.focus()
            if mode == 'cross':
                paint(stage, row)
            else:
                sleep(.020)
        finally:
            xtest.fake_input(conn, X.KeyRelease, code)
            conn.sync()
        assert events(conn, origin, code) == (0, int(mode in ('released', 'clean')))
        if BOUNDARY:
            assert not conn.query_keymap()[code // 8] & (1 << (code % 8))
        if mode in ('released', 'clean'):
            host.focus()
        if mode == 'clean':
            paint(stage, row)
        row['expected'] = 0
    else:
        host.focus()
        start = monotonic()
        if mode == 'frame':
            paint(stage, row)
        elif mode == 'delay':
            sleep(.070)
        row['pause_ms'] = ms(start)
        inject(stage, key, 20)
        row['expected'] = 1
    row['step'] = 'observe'
    # Quarantine all transfer receipts, including unexpected input from the
    # origin. Only the explicit, subsequent two-letter probe reaches a PTY.
    data = observe(stage)
    want = b'f8\n' if key == 'F8' else b'text a\n'
    row['received'] = data.count(want)
    row['unexpected'] = data != want * row['expected']
    row['other'] = data != want * row['received']
    if BOUNDARY:
        repeat(stage, pair, row)
    row['step'] = 'finished'


def main(root, release, keeper):
    screen = Surface()
    with ExitStack() as scope:
        scope.callback(screen.conn.close)
        log = scope.enter_context((root / 'private.log').open('w'))
        out = scope.enter_context((root / 'samples.jsonl').open('x'))
        origin = screen.root.create_window(
            -8, -8, 1, 1, 0, X.CopyFromParent, X.InputOutput, X.CopyFromParent,
            override_redirect=1, event_mask=X.KeyPressMask | X.KeyReleaseMask)
        origin.map()
        screen.conn.sync()
        pair = Pair(scope, root / 'session', keeper)
        for i, name in enumerate(HOSTS):
            with process(command(name, release), log) as proc:
                stage = view(screen, pair.model, proc)
                stage.render(check=True)
                hidden(stage.host)
                for rep in range(4):
                    key = 'a' if BOUNDARY else ('a', 'F8')[(i + rep) % 2]
                    for j in range(len(MODES)):
                        mode = MODES[(i + rep + j) % len(MODES)]
                        row = dict(host=name, rep=rep, key=key, mode=mode)
                        try:
                            transfer(stage, origin, row, pair)
                        except ERRORS as exc:
                            failure(row, exc, log)
                        record(out, row)
                        hidden(stage.host)
                pair.check_draft()
            print(name, 'transfers finished', flush=True)


if __name__ == '__main__':
    main(*arguments())
