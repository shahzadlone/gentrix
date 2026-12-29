"""Return to shell result on a private X server. No Qt observe/repaint mode."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import fcntl
from math import ceil
import os
from secrets import randbelow
from select import select
import signal
from time import monotonic_ns, sleep

from PIL import Image
from Xlib import X, XK
from Xlib.ext import damage

from desktop import Window, wait_for
from frontier.gents.trial import focus, mapped, running, screen


SAMPLES = 20
ROWS = 24
HOLD_MS = 500
LIMIT_MS = 2000


def ms(ns):
    return round(ns / 1_000_000, 3)


class Pixels(Window):
    """Reuse XTest chords and typing, not Window's instrumented title reader."""

    def __init__(self, conn):
        self.conn = conn
        self.root = conn.screen().root
        win = wait_for(lambda: mapped(self.root, ''), 'Qt window')
        geometry = win.get_geometry()
        assert (geometry.width, geometry.height) == (1400, 900)
        win.configure(x=0, y=0)
        focus(win, conn)
        assert conn.damage_query_version().major_version == 1
        self.damage = win.damage_create(damage.DamageReportNonEmpty)
        self.key('Alt_L+3')
        self.key('Control_L+l')

    def pixels(self, x, y, width, height):
        return self.root.get_image(x, y, width, height, X.ZPixmap, 0xFFFFFFFF).data

    def chart(self):
        # The first output in the 1400x900 layout starts at x=284. Learn
        # line pitch and glyph raster from Qt itself, not a font renderer.
        x, y, width, height = 280, 182, 140, 520
        raw = self.pixels(x, y, width, height)
        stride = width * 4
        ink = [max(raw[i+1:i+stride:4]) > 160 for i in range(0, len(raw), stride)]
        tops = [i for i, lit in enumerate(ink) if lit and not ink[i-1]]
        if len(tops) != ROWS:
            return
        pitch = tops[1] - tops[0]
        if not all(top == tops[0] + i * pitch for i, top in enumerate(tops[:-1])):
            return
        start = tops[0] - 2
        self.box = (x, y + start + (ROWS - 2) * pitch, width, pitch)
        tokens = [
            raw[(start+i*pitch)*stride:(start+(i+1)*pitch)*stride]
            for i in range(SAMPLES)
        ]
        if len(set(tokens)) == SAMPLES:
            return tokens

    def drain(self):
        while self.conn.pending_events():
            self.conn.next_event()
        # Rearm before readback: any intervening paint is either in the
        # GetImage reply or wakes us up again. No polling or Qt calls.
        self.conn.damage_subtract(self.damage)
        return self.pixels(*self.box)

    def enter(self, target, unlock=None):
        assert self.drain() != target
        start = monotonic_ns()
        self.chord(XK.XK_Return)
        self.conn.flush()
        release = start + HOLD_MS * 1_000_000
        deadline = start + LIMIT_MS * 1_000_000
        reads = 0
        hit = released = None
        while True:
            now = monotonic_ns()
            if unlock and released is None:
                if now >= release:
                    released = unlock()
                elif hit is not None:
                    sleep((release - now) / 1e9)
                    continue
            if hit is not None or now >= deadline:
                break
            until = release if unlock and released is None else deadline
            if self.conn.pending_events() or select([self.conn], [], [], (until - now) / 1e9)[0]:
                reads += 1
                if self.drain() == target:
                    hit = monotonic_ns()
        return dict(
            visible_ms=ms(hit - start) if hit is not None and hit <= deadline else None,
            released_ms=ms(released - start) if released is not None else None,
            reads=reads,
        )

    def capture(self, out, stem, target):
        raw = self.pixels(0, 0, 1400, 900)
        image = Image.frombytes('RGB', (1400, 900), raw, 'raw', 'BGRX')
        x, y, w, h = self.box
        assert image.crop((x, y, x+w, y+h)) == Image.frombytes('RGB', (w, h), target, 'raw', 'BGRX')
        image.save(out / 'images' / (stem + '.webp'), lossless=True)


@contextmanager
def seat(stage, root):
    display = ':' + str(12000 + randbelow(16000))
    home = root / 'seat'
    with screen(home, display, ['Xvfb', '-screen', '0', '1440x960x24']) as conn:
        env = dict(os.environ, DISPLAY=display, HOME=str(home), XDG_RUNTIME_DIR=str(home),
                   QT_QPA_PLATFORM='xcb', QT_SCALE_FACTOR='1', LIBGL_ALWAYS_SOFTWARE='1',
                   DBUS_SESSION_BUS_ADDRESS='disabled:')
        assert 'GENTRIX_DESKTOP_OBSERVE' not in env
        with running([stage / 'window', root / 'desktop.sock'], env=env):
            yield Pixels(conn)


@contextmanager
def save_gate(root, state, do):
    # Store::save creates witness.next before its CAS. A write lease blocks
    # exactly that open, without suspending Qt, a keeper or another space.
    folder = root / state['space']
    witness = folder / 'witness'
    old = witness.read_bytes()
    signal_set = {signal.SIGIO}
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, signal_set)
    try:
        with ThreadPoolExecutor(1) as pool, (folder / 'witness.next').open('xb') as file:
            fd = file.fileno()
            inode = os.fstat(fd).st_ino
            fcntl.fcntl(fd, fcntl.F_SETOWN, os.getpid())
            fcntl.fcntl(fd, fcntl.F_SETLEASE, fcntl.F_WRLCK)
            saving = pool.submit(do, state, 'select', tab=1)
            assert signal.sigtimedwait(signal_set, 3) is not None
            assert fcntl.fcntl(fd, fcntl.F_GETLEASE) == fcntl.F_UNLCK

            def unlock():
                assert not saving.done() and os.fstat(fd).st_size == 0
                released = monotonic_ns()
                fcntl.fcntl(fd, fcntl.F_SETLEASE, fcntl.F_UNLCK)
                return released

            yield unlock
            assert saving.result(timeout=5)['epoch'] == state['epoch']
            assert witness.stat().st_ino == inode and witness.read_bytes() != old
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)


def summarize(trials):
    times = sorted(t['visible_ms'] for t in trials if t['visible_ms'] is not None)
    def rank(p):
        return times[ceil(p * len(times)) - 1] if times else None
    return dict(n=len(trials), missed=len(trials) - len(times),
                p50=rank(0.5), p95=rank(0.95), max=rank(1),
                before_release=sum(t['released_ms'] is not None and t['visible_ms'] is not None
                                   and t['visible_ms'] < t['released_ms'] for t in trials),
                trials=trials)


def exercise(STAGE, ROOT, OUT, proc, start, call, do, pane, output):
    gamma = do(call('gamma'), 'split', tab=1)
    gamma = do(gamma, 'resize', tab=1, pane=0, rows=ROWS, cols=56)
    beta = call('beta')
    # Populate all 24 rows so the last output stays put as the PTY scrolls.
    do(gamma, 'run', tab=1, pane=0, text="printf 'total %s\\n' {7001..7023}")
    chart = pane(output('gamma', 'total 7023'))
    assert chart['text'].splitlines() == [f'total {n}' for n in range(7001, 7024)] + ['lab $']
    shots = []
    with seat(STAGE, ROOT) as ui:
        targets = wait_for(ui.chart, '23 calibration sums and prompt')
        # Negative control: even the literal answer on a prompt line must not
        # match the independently rendered output line. Then warm up Return.
        previous = ui.drain()
        ui.key('Control_L+Tab')
        ui.type(': total 7001')
        ui.key('Return')
        ctrl = output('gamma', 'lab $ : total 7001')
        assert pane(ctrl)['text'].endswith('lab $ : total 7001\nlab $')
        wait_for(lambda: ui.drain() != previous, 'literal answer echoed on the prompt')
        assert ui.drain() not in targets
        ui.type('echo total $((7000+20))')
        assert ui.enter(targets[-1])['visible_ms'] is not None
        last = pane(call('gamma'))
        assert last['text'].endswith('total 7020\nlab $')
        writes = 0
        groups = {k: [] for k in ('quiet', 'noise', 'same', 'other')}

        def sample(group, n, gate=None):
            nonlocal last, writes
            cmd = f'echo total $((7000+{n}))'
            answer = f'total {7000+n}'
            assert answer not in cmd
            ui.type(cmd)
            # Vary the launch phase rather than firing only immediately after
            # the preceding paint. The two split loads use the same pattern.
            pause_ms = (20, 185, 90, 310, 240)[len(groups[group]) % 5]
            sleep(pause_ms / 1000)
            if gate is None:
                trial = ui.enter(targets[n-1])
            else:
                with save_gate(ROOT, gate, do) as unlock:
                    trial = ui.enter(targets[n-1], unlock)
            state = call('gamma')  # After timing only: never chase output via RPC.
            left = pane(state)
            assert state['epoch'] == gamma['epoch'] and left['shell'] == chart['shell']
            expected = last['text'].splitlines()[2:-1] + [f'lab $ {cmd}', answer, 'lab $']
            assert left['writer'] > last['writer'] and left['text'].splitlines() == expected, left
            last = left
            writes += 1
            trial.update(answer=answer, pause_ms=pause_ms, neighbor_offset=pane(state, 1, 1)['offset'])
            groups[group].append(trial)

        for n in range(1, SAMPLES+1):
            sample('quiet', n)

        stream = (
            "n=0; until read -rt .004; do ((++n)); "
            "printf \"batch $n | output row %03d\\n\" {1..128}; done; "
            "printf '\\nblocks:%d\\nstream-end\\n' \"$n\""
        )
        do(gamma, 'run', tab=1, pane=1, text=stream)
        for n in range(1, SAMPLES+1):
            sample('noise', n)
        ui.capture(OUT, 'visible-split', targets[-1])
        shots.append(['visible-split', 'Build, after Return. The left shell evaluated 7000 + 20; the right shell is still printing batches.'])
        do(gamma, 'run', tab=1, pane=1, text='')
        noisy = pane(output('gamma', 'stream-end', 1, 1), 1, 1)
        (blocks,) = [int(line[7:]) for line in noisy['text'].splitlines() if line.startswith('blocks:')]
        offsets = [t['neighbor_offset'] for t in groups['noise']]
        assert all(b > a for a, b in zip(offsets, offsets[1:]))
        assert noisy['shell'] == pane(gamma, 1, 1)['shell'] and blocks > 0
        for n in range(1, 13, 2):
            pair = [('same', gamma), ('other', beta)]
            if n % 4 == 3:
                pair.reverse()
            for i, (group, gate) in enumerate(pair):
                sample(group, n+i, gate)
        return dict(shots=shots, groups={k: summarize(v) for k, v in groups.items()},
                    hold_ms=HOLD_MS, deadline_ms=LIMIT_MS, crop=ui.box,
                    neighbor_bytes=offsets[-1]-offsets[0], blocks=blocks,
                    shell=chart['shell'], writes=writes)
