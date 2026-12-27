"""Replay the selectable workspace on private mixed-mode Wayland outputs only."""

import io
import json
import os
from pathlib import Path
from select import select
import subprocess as sp
import sys
from contextlib import ExitStack
from time import monotonic, sleep

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from adaptation.scale.probe import compositor, ipc
from adaptation.scale.collect import collect
from engineering.displays.cross import control

A, B = 'HEADLESS-1', 'HEADLESS-2'
WIDTH, HEIGHT = 1344, 900
COLORS = [(206, 70, 38), (40, 106, 212)]
ROUTES = {
    'up': ((100, 60), (150, 120), (200, 75), (125, 144)),
    'down': ((200, 144), (125, 75), (100, 120), (150, 60)),
}


def configure(name, mode, x):
    percent, hz = mode
    w, h = WIDTH * percent // 100, HEIGHT * percent // 100
    control(f'output {name} enable mode {w}x{h}@{hz}Hz scale {percent / 100} pos {x} 0')


def layout(expected):
    screens = {}
    for out in ipc('-t', 'get_outputs'):
        if not out['active']:
            continue
        name, rect, mode = out['name'], out['rect'], out['current_mode']
        pct, hz, x = expected[name]
        size = [mode['width'], mode['height']]
        if (rect != dict(x=x, y=0, width=WIDTH, height=HEIGHT)
                or out['scale'] != pct / 100 or mode['refresh'] != hz * 1000
                or size != [WIDTH * pct // 100, HEIGHT * pct // 100]):
            raise ValueError('output mode not applied')
        screens[name] = dict(x=x, percent=pct, hz=hz, size=size)
    if screens.keys() != expected.keys():
        raise ValueError('wrong active outputs')
    return screens


def window(node, pid):
    if node.get('pid') == pid:
        return node
    for child in node['nodes'] + node['floating_nodes']:
        if found := window(child, pid):
            return found


def read(name, screen):
    scale = screen['percent'] / 100
    raw = sp.check_output(['grim', '-o', name, '-s', str(scale), '-t', 'ppm', '-'], timeout=5)
    image = Image.open(io.BytesIO(raw))
    if list(image.size) != screen['size']:
        raise ValueError('capture not at output resolution')
    image.load()
    return image


def guest(side):
    image = Image.new('RGBA', (560, 448), COLORS[side])
    draw = ImageDraw.Draw(image)
    for x in range(64, 496):
        shade = (x % 2) * 255
        draw.line((x, 200, x, 247), fill=(shade, shade, shade))
    return f'image {side}\n'.encode() + image.tobytes()


def marker(side, n):
    return (22 + (n % 20) * 10, 85 + side * 128, 236 - (n // 20) * 12)


def update(side, n):
    r, g, b = marker(side, n)
    lines = ''.join(f'{n:03}   Ridgeline  {i}   界   cafe\u0301   {"#" * (12 + n % 20)}\n' for i in range(10))
    return f'view {side} {r} {g} {b}   revision {n}\n{lines}'.encode()


def send(proc, data):
    proc.stdin.write(data)
    proc.stdin.flush()


def inspect(image, side, scale, dx, n):
    def point(x, y):
        return round((dx + x) * scale), round(y * scale)

    def near(x, y, rgb):
        pixel = image.getpixel(point(x, y))
        return all(abs(a - b) <= 4 for a, b in zip(pixel, rgb, strict=True))

    base = 112 + side * 560
    text = image.crop((*point(base + 16, 100), *point(base + 530, 294))).convert('L')
    ink = sum(text.histogram()[120:])
    y = point(0, 630)[1]
    band = image.crop((point(base + 80, 0)[0], y, point(base + 480, 0)[0], y + 1))
    hist = band.getchannel('G').histogram()
    return dict(marker=near(base + 516, 74, marker(side, n)), ink=ink,
                guest=all(near(base + x, y, COLORS[side]) for x in (6, 554) for y in (414, 850)),
                midtones=sum(hist[17:239]), samples=band.width)


def capture(work, state, phase, revisions):
    images = {}
    panes = []
    for side, name in enumerate(state['panes']):
        screen = state['outputs'][name]
        if name not in images:
            images[name] = read(name, screen)
        panes.append(inspect(images[name], side, screen['percent'] / 100,
                             state['x'] - screen['x'], revisions[side]))
    matched = all(pane['marker'] and pane['guest'] and pane['ink'] >= 300 for pane in panes)
    frame = dict(phase=phase, matched=matched, panes=panes,
                 offset=(work / 'server.log').stat().st_size)
    state['frames'].append(frame)
    if not matched:
        for name, image in images.items():
            image.save(work / f"{state['step']}-{phase}-{name}.png", compress_level=1)
    return frame


def burst(proc, revisions):
    # The changed frame precedes this burst; no input or capture in the offer loop.
    packets = [update(0, revisions[0] + n) for n in range(1, 49)]
    start = monotonic()
    for i, packet in enumerate(packets):
        delay = start + i / 240 - monotonic()
        if delay > 0:
            sleep(delay)
        send(proc, packet)
    revisions[0] += len(packets)
    return round((monotonic() - start) * 1000, 2)


class Seat:
    def __init__(self, stack):
        self.device = stack.enter_context(sp.Popen(
            [Path(os.environ['TMPDIR']) / 'seat'], stdin=sp.PIPE, stdout=sp.PIPE,
            env={**os.environ, 'LAB_WAYLAND': os.environ['WAYLAND_DISPLAY']}))
        stack.callback(self.device.kill)
        self.ready()

    def ready(self):
        if not select([self.device.stdout], [], [], 3)[0] or self.device.stdout.readline() != b'ok\n':
            raise RuntimeError('private seat disconnected')

    def event(self, op, value, other=0):
        send(self.device, f'{op} {value} {other}\n'.encode())
        self.ready()

    def click(self, x, y):
        self.event('m', self.origin + x, y)
        sleep(.04)
        self.event('b', 1)
        sleep(.035)
        self.event('b', 0)
        sleep(.05)

    def key(self, code):
        self.event('k', code, 1)
        sleep(.025)
        self.event('k', code, 0)

    def receive(self):
        if select([self.proc.stdout], [], [], .4)[0]:
            return self.proc.stdout.readline().decode().strip().split()
        return []

    def check(self, state, drafts):
        screens = state['outputs']
        self.origin = state['x'] - min(o['x'] for o in screens.values())
        self.event('w', len(screens) * WIDTH)
        if drafts[1]:
            self.key(32)  # d, before any click on the new output
            drafts[1] += 'd'
            state['held'] = self.receive() == ['edit', '1', drafts[1]]
        state['inputs'] = []
        for side in range(2):
            x, y = [(554, 38), (6, 397)][side]
            self.click(112 + 560 * side + x, 408 + y)
            msg = self.receive()
            error = None
            if msg[:2] == ['guest', str(side)] and len(msg) == 4:
                error = [int(msg[2]) - x, int(msg[3]) - y]
            self.key(45)  # x
            key = self.receive() == ['guestkey', str(side), 'x']
            self.click(282 + 560 * side, 331)
            self.key([30, 48][side])  # a / b
            drafts[side] += 'ab'[side]
            edit = self.receive() == ['edit', str(side), drafts[side]]
            state['inputs'].append(dict(error=error, key=key, draft=edit))


def trial(work, app, route, row, switch):
    start, target, dense, opposite = ROUTES[route]
    with compositor(work, start[0]) as home, ExitStack() as stack:
        configure(A, start, 0)
        log = stack.enter_context((work / 'app.log').open('wb'))
        seat = Seat(stack)
        proc = stack.enter_context(sp.Popen([app], cwd=home, stdin=sp.PIPE, stdout=sp.PIPE,
                                            stderr=log, bufsize=0))
        stack.callback(proc.kill)
        seat.proc = proc
        try:
            deadline = monotonic() + 10
            while not window(ipc('-t', 'get_tree'), proc.pid):
                if proc.poll() is not None:
                    return
                if monotonic() > deadline:
                    row['error'] = 'No window'
                    return
                sleep(.05)
            control('floating enable')
            control('resize set 1344 900')
            control('move absolute position 0 0')
            drafts = ['', '']
            revisions = [0, 0]
            for side in range(2):
                send(proc, guest(side))

            def checkpoint(step, x, screens, panes, stream=False):
                sleep(.45)
                state = dict(step=step, x=x, outputs=layout(screens), panes=panes, frames=[])
                node = window(ipc('-t', 'get_tree'), proc.pid)
                rect = node['rect']
                state.update(visible=node['visible'], focused=node['focused'])
                if rect != dict(x=x, y=0, width=WIDTH, height=HEIGHT):
                    raise ValueError(('window not in position', step, rect))
                row['states'].append(state)
                if step != 'start':
                    capture(work, state, 'quiet', revisions)
                for side in range(2):
                    revisions[side] += 1
                    send(proc, update(side, revisions[side]))
                sleep(.25)
                capture(work, state, 'changed', revisions)
                if stream:
                    state['offer_ms'] = burst(proc, revisions)
                    sleep(.2)
                    capture(work, state, 'tail', revisions)
                if step != 'withdraw':
                    seat.check(state, drafts)

            single = {A: (*start, 0)}
            pair = {**single, B: (*target, WIDTH)}
            checkpoint('start', 0, single, [A, A], True)
            control('create_output')
            configure(B, target, WIDTH)
            control('move absolute position 672 0')
            checkpoint('seam', 672, pair, [A, B])
            control('move absolute position 1344 0')
            checkpoint('land', WIDTH, pair, [B, B], True)
            refresh = (target[0], dense[1])
            configure(B, refresh, WIDTH)
            checkpoint('rate', WIDTH, {**single, B: (*refresh, WIDTH)}, [B, B], True)
            configure(B, dense, WIDTH)
            checkpoint('scale', WIDTH, {**single, B: (*dense, WIDTH)}, [B, B])
            control(f'output {B} disable')
            # First observe without sending input. Sway can report a focused node
            # in a hidden workspace. Compare focusing it with switching away/back.
            checkpoint('withdraw', 0, single, [A, A])
            if switch:
                control('workspace number 1')
                control('workspace number 2')
            else:
                control(f'[pid={proc.pid}] focus')
            checkpoint('recover', 0, single, [A, A])
            configure(B, opposite, -WIDTH)
            control(f'[pid={proc.pid}] move absolute position -1344 0')
            control(f'[pid={proc.pid}] focus')
            reversed_pair = {**single, B: (*opposite, -WIDTH)}
            checkpoint('left', -WIDTH, reversed_pair, [B, B])
            control('move absolute position 0 0')
            checkpoint('return', 0, reversed_pair, [A, A])
            proc.stdin.close()
            proc.wait(timeout=5)
        finally:
            row['exit'] = proc.poll()


def main(surface, egui, out, *names):
    if (os.environ.get('WLR_BACKENDS') != 'headless' or 'DISPLAY' in os.environ
            or not os.environ['HOME'].startswith('/tmp/gx-density.')):
        raise SystemExit('run via run.sh only')
    clients = {name: surface / name / 'desk' for name in ('qt', 'gpui')}
    clients['egui-base'] = surface / 'egui/desk'
    clients['egui'] = egui
    switch = names[:1] == ('--switch',)
    if switch:
        names = names[1:]
    results = dict(sway=sp.check_output(['sway', '--version'], text=True).strip(), clients={})
    for name in names or clients:
        routes = results['clients'][name] = {}
        for route in ROUTES:
            work = out / f'{name}-{route}'
            work.mkdir()
            row = routes[route] = dict(states=[])
            try:
                trial(work, clients[name], route, row, switch)
            except (sp.TimeoutExpired, BrokenPipeError) as exc:
                row['error'] = type(exc).__name__
            collect(work, row)
            print(name, route, row.get('exit'), row.get('diagnostic'),
                  [(s['step'], sum(f['matched'] for f in s['frames']), s.get('held'),
                    s.get('inputs')) for s in row['states']], flush=True)
            (out / 'results.json').write_text(json.dumps(results, separators=(',', ':')) + '\n')


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:4]), *sys.argv[4:])
