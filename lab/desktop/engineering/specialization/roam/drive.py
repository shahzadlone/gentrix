"""Actual workspace launches, a second rendered reader, a private delayed TCP link and two PTYs."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess as sp
import sys
from time import monotonic
import traceback
from types import SimpleNamespace

from PIL import Image, ImageChops

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[1] / 'workspace'
sys.path[:0] = [str(WORKSPACE), str(HERE.parents[3])]
from acceptance import HOSTS, Surface, desktop, type_in, click, wait_for, ms
from keeper.trial import Stream, until
from session import Session
from scene import Scene
from engineering.specialization.roam.phone import handset
from engineering.specialization.roam.wire import DELAY, JITTER, connect, namespace

PREFIX = 'lab $ printf'
STAGED = PREFIX + ' M >> count'
CHANGED = STAGED + 's'
COMMITTED = CHANGED + '\nlab $'
SECOND = 'printf P >> counts; echo sent'
SENT = COMMITTED + ' ' + SECOND + '\nsent\nlab $'
BACK = SENT + ' echo home\nhome\nlab $'


def text(snap):
    return '\n'.join(line.rstrip() for line in snap.text.strip().splitlines())


def exercise(scope, row, phone, pipe, desk, model, project, pictures):
    rig = SimpleNamespace(root=model.shells.directory, stack=scope, epoch=model.shells.epoch)
    watch = Stream(rig, observer=True)
    other = Stream(rig, pane=1, observer=True)
    original = watch.expect('lab $')
    untouched = other.expect('lab $')
    row['grid'] = [original.cols, original.rows]
    receipt = project / 'counts'
    misplaced = project / 'count'
    scene = Scene(model)
    targets = {}
    for prompt in (PREFIX, STAGED, CHANGED, COMMITTED, SENT, BACK):
        model.lines[0] = prompt
        targets[prompt] = scene.paint(reduced=True).crop((276, 166, 775, 312))

    def shown(prompt):
        def matches():
            frame = desk.screen.grab(276, 166, 499, 146)
            delta = ImageChops.difference(frame, targets[prompt])
            if all(hi <= 4 for lo, hi in delta.getextrema()):
                return frame

        image = wait_for(matches, 'desktop prompt pixels', 5)
        assert text(watch.get()) == prompt
        row['desktop_checks'] += 1
        return image

    def snapshot(reader, expected, tx):
        snap = reader.get()
        assert text(snap) == expected
        assert (snap.epoch, snap.shell, snap.cols, snap.rows, snap.size) == (
            original.epoch, original.shell, original.cols, original.rows, original.size)
        tx(json.dumps(dict(text=text(snap), cols=snap.cols, rows=snap.rows)).encode() + b'\n')

    def trial(rx, tx):
        assert rx.readline() == b'Open as reader\n'
        reader = Stream(rig, observer=True)
        assert reader.ask('writer 0') == reader.ask('key 0 1 0d') == reader.ask('resize 0 36 12') == 'observer'
        row['denied'] = 3
        snapshot(reader, PREFIX, tx)
        assert rx.readline() == b'Take control\n'
        writer = Stream(rig)
        generation = writer.grant()
        snapshot(reader, PREFIX, tx)
        assert rx.readline() == b'Append without Return\n'
        writer.key(b' M >> count')
        reader.expect(STAGED)
        snapshot(reader, STAGED, tx)
        assert rx.readline() == b'Press Return\n'
        result = writer.ask(f'key {generation} 2 0d')
        row['return'] = result if result in ('stale', 'written 1') else 'unexpected'
        assert result == 'stale'
        reader.expect(CHANGED)
        tx(b'stale\n')
        snapshot(reader, CHANGED, tx)
        assert rx.readline() == b'Take control again\n'
        writer.grant()
        snapshot(reader, COMMITTED, tx)
        assert rx.readline() == b'Send and run\n'
        writer.key(SECOND.encode() + b'\r')
        until(lambda: receipt.read_bytes() == b'MP', 'second effect')
        writer.close()
        reader.close()
        # The write took effect. Drop TCP before returning a single byte of acknowledgement.

    def reconnect(rx, tx):
        assert rx.readline() == b'Reconnect as reader\n'
        reader = Stream(rig, observer=True)
        assert reader.ask('writer 0') == reader.ask('key 0 1 0d') == reader.ask('resize 0 36 12') == 'observer'
        row['denied'] += 3
        snapshot(reader, BACK, tx)
        reader.close()

    def show(*args):
        pic = phone.show(*args)
        row['phone_checks'] += 1
        return pic

    row['phase'] = 'desktop draft'
    type_in(desk, 'printf')
    shown(PREFIX)
    row['phase'] = 'read'
    show(None, 'Not connected', 'Open as reader', 'Opening this pane will not take the keyboard.')
    start = monotonic()
    action = phone.tap()
    with connect(pipe, trial) as (send, replies):
        send(action)
        snap = json.loads(replies.readline())
        show(snap, 'Read only', 'Take control', 'Keep the desktop grid. Take input only.')
        row['read_ms'] = ms(start)
        row['phase'] = 'control'
        start = monotonic()
        send(phone.tap())
        snap = json.loads(replies.readline())
        show(snap, 'Phone has control', 'Append without Return', 'Add to this line:   M >> count')
        row['control_ms'] = ms(start)
        row['phase'] = 'append'
        start = monotonic()
        send(phone.tap())
        shown(STAGED)
        row['append_to_desktop_ms'] = ms(start)
        snap = json.loads(replies.readline())
        first = show(snap, 'Phone has control', 'Press Return', 'This line has not run yet.')
        row['append_both_ms'] = ms(start)
        row['phase'] = 'crossing'
        start = monotonic()
        send(phone.tap())
        type_in(desk, 's')  # Session.input → keeper send takes a NEW writer generation.
        assert replies.readline() == b'stale\n'
        snap = json.loads(replies.readline())
        second = show(snap, 'Return refused', 'Take control again', 'Desktop edited the line. Nothing was sent.', True)
        row['refusal_ms'] = ms(start)
        shown(CHANGED)
        assert not receipt.exists() and not misplaced.exists()
        row['phase'] = 'desktop submit'
        start = monotonic()
        type_in(desk, ['Return'])
        shown(COMMITTED)
        row['submit_to_desktop_ms'] = ms(start)
        assert receipt.read_bytes() == b'M'
        row['phase'] = 'lose reply'
        send(phone.tap())
        snap = json.loads(replies.readline())
        show(snap, 'Phone has control', 'Send and run', SECOND)
        start = monotonic()
        send(phone.tap())
        assert replies.read(1) == b''
        third = show(snap, 'Delivery unknown', 'Reconnect as reader', 'Cached screen. Do not repeat the send.', True)
        row['unknown_ms'] = ms(start)
    row['phase'] = 'offline'
    shown(SENT)
    type_in(desk, [*'echo home', 'Return'])
    shown(BACK)
    row['phase'] = 'rejoin'
    start = monotonic()
    action = phone.tap()
    with connect(pipe, reconnect) as (send, replies):
        send(action)
        snap = json.loads(replies.readline())
        last = show(snap, 'Read only', None, 'Live again. Check history before any new send.')
        row['reconnect_ms'] = ms(start)
    assert receipt.read_bytes() == b'MP' and not misplaced.exists()
    row['effects'] = receipt.stat().st_size
    after = other.get()
    assert (after.shell, after.offset, after.text) == (untouched.shell, untouched.offset, untouched.text)
    row['other_unchanged'] = True
    if pictures:
        sheet = Image.new('RGB', (4 * first.width + 3, first.height), '#454b47')
        for i, frame in enumerate((first, second, third, last)):
            sheet.paste(frame, ((first.width + 1) * i, 0))
        sheet.save(pictures, lossless=True)
    row['phase'] = 'leave'
    click(desk.screen, 1210, 78)
    assert desk.proc.wait(timeout=10) == 0
    row['phase'] = 'complete'


def run(out, release, keeper, names):
    if not __debug__ or os.environ['DISPLAY'] != os.environ['GENTRIX_PRIVATE_DISPLAY'] or os.environ['DISPLAY'] != ':755':
        raise RuntimeError('requires isolated GPU seat 755 with assertions enabled')
    rows = {}
    data = dict(delay_ms=DELAY, jitter_ms=JITTER, rows=rows)
    with ExitStack() as stack:
        screen = Surface()
        stack.callback(screen.conn.close)
        log = stack.enter_context((out / 'private.log').open('w'))
        phone = stack.enter_context(handset(log))
        pipe = stack.enter_context(namespace())
        for name in names or HOSTS:
            if name not in HOSTS:
                raise ValueError(name)
            root = out / name
            project = root / 'Ridgeline'
            root.mkdir(mode=0o700)
            project.mkdir()
            row = rows[name] = dict(phase='open', open_ms=[], desktop_checks=0, phone_checks=0)
            try:
                with ExitStack() as scope:
                    model = Session(root, keeper, project)
                    scope.callback(model.shells.request, 'stop')
                    model.close()
                    args = [sys.executable, '-B', WORKSPACE / 'launch.py', '--keeper', keeper,
                            '--session', root, '--client', name, '--build', release.parent, '--reduced-motion']
                    desk = scope.enter_context(desktop(args, log, screen, row))
                    exercise(scope, row, phone, pipe, desk, model, project,
                             out / 'phone.webp' if name == 'gpui' else None)
            except (AssertionError, RuntimeError, OSError, ValueError, sp.SubprocessError) as exc:
                traceback.print_exc(file=log)
                log.flush()
                row['failure'] = type(exc).__name__
            print(name, row, flush=True)
            (out / 'results.json').write_text(json.dumps(data, separators=(',', ':')) + '\n')
    if not all(row['phase'] == 'complete' for row in rows.values()):
        raise SystemExit(1)


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:4]), sys.argv[4:])
