"""Isolate signed RGB changes in the old matrix's Tk label stack, not its newer blitter."""

from contextlib import ExitStack
from time import monotonic, sleep

from PIL import ImageChops

from fixture import (ERRORS, HOSTS, Host, Surface, X, arguments, command, failure,
                     fields, hidden, ms, process, record, wait_for)
from shells import Shells


def signature(a, b):
    delta = ImageChops.difference(a, b)
    r, g, blue = delta.split()
    mask = ImageChops.lighter(ImageChops.lighter(r, g), blue)
    # Report the absolute screen box, not any text, hashes or screenshots.
    bounds = mask.getbbox()
    if not bounds:
        return None
    x0, y0, x1, y1 = bounds
    return dict(pixels=390 * 390 - mask.histogram()[0],
                box=[245 + x0, 78 + y0, 245 + x1, 78 + y1])


def sample(desk, shells, identity, row):
    def read():
        return desk.screen.grab(245, 78, 390, 390)

    focus = row['focus']
    mode = row['mode']
    name = row['host']
    row['step'] = 'remap'
    if mode != 'mapped':
        desk.window.map()
        wait_for(lambda: desk.window.get_attributes().map_state == X.IsViewable, 'map', 5)
    if focus == 'map':
        desk.focus()
    row['step'] = 'result'
    shells.request('send', 0, data=b'((counter+=1)); echo $LABEL:$$:$counter\r')
    value = f"{identity}:{row['cycle']}\n"
    text = shells.wait_for(0, value)
    row['prompt'] = value + 'lab $\n' in text
    split = row['width']
    row['step'] = 'active'
    active = fields(name, split, 'Active', text)
    desk.paint(active, (b'', b''))
    initial = read()
    if focus == 'paint':
        desk.focus()
    row['step'] = 'F8'
    desk.press('F8')
    shells.request('park', 0)
    settled = read()
    desk.paint(fields(name, 560, 'Parked', 'Parked'), (b'', b''))
    cover = read()
    row['step'] = 'F9'
    desk.press('F9')
    shells.request('resume', 0)
    latest = shells.request('capture', 0)
    row['same_pty'] = latest == text
    row['step'] = 'pixels'
    # Even if a late prompt arrived, replay exactly the *scene*, never the
    # command. This isolates pixels from valid differences in shell output.
    desk.paint(active, (b'', b''))
    first = read()
    t = monotonic()
    final = first
    while final != initial and monotonic() - t < 3:
        sleep(.004)
        final = read()
    row['converged'] = final == initial
    row['wait_ms'] = ms(t)
    sleep(.025)
    quiet = read()
    row['drift'] = signature(initial, settled)
    row['at_marker'] = signature(initial, first)
    row['later'] = signature(first, quiet)
    row['steady'] = signature(settled, quiet)
    row['covered'] = settled != cover and quiet != cover
    if mode != 'mapped':
        hidden(desk)
    row['step'] = 'finished'


def arm(root, screen, release, keeper, log, out, name, mode, focus):
    with ExitStack() as scope:
        shells = Shells.start(root / f'{name}-{mode}-{focus}', keeper, 1, root)
        scope.callback(shells.request, 'stop')
        shells.request('resize', 0, 68, 16)
        shells.request('send', 0, data=f'export LABEL={name}; counter=0; echo $LABEL:$$\r'.encode())
        initial = shells.wait_for(0, name + ':')
        identity = next(s.strip() for s in initial.splitlines() if s.strip().startswith(name + ':'))
        proc = scope.enter_context(process(command(name, release), log))
        desk = Host(screen, proc)
        desk.paint(fields(name, 560, 'Attached', initial), (b'', b''))
        if mode != 'mapped':
            hidden(desk)
        for epoch in range(16):
            # Match the old sequence, even when comparing with Qt.
            width = 448 if (HOSTS.index('tk') + epoch) % 2 else 672
            row = dict(host=name, mode=mode, focus=focus, cycle=epoch + 1,
                       width=560 if mode == 'fixed' else width)
            try:
                sample(desk, shells, identity, row)
            except ERRORS as exc:
                failure(row, exc, log)
                record(out, row)
                break
            record(out, row)


def main(root, release, keeper):
    screen = Surface()
    with ExitStack() as scope:
        scope.callback(screen.conn.close)
        log = scope.enter_context((root / 'private.log').open('w'))
        out = scope.enter_context((root / 'samples.jsonl').open('x'))
        for name, mode in [('tk', 'alternating'), ('tk', 'fixed'),
                           ('tk', 'mapped'), ('qt', 'alternating')]:
            for focus in ['map', 'paint']:
                arm(root, screen, release, keeper, log, out, name, mode, focus)
                print(name, mode, focus, flush=True)


if __name__ == '__main__':
    main(*arguments())
