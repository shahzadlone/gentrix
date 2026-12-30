"""Short X11 diagnostic on the real client. Pixel readback is NOT a presentation clock."""
import json
import os
from pathlib import Path
import select
import subprocess as sp
import sys
import time
import tty
import unittest

from runtime import LocalDesk, stop

HERE = Path(__file__).resolve()
KEYS = 'asdfghjklqwertyuiopz'
NS = 1_000_000
PERIOD = 35 * NS
NOW = time.monotonic_ns


def color(index):
    return 231 - index * 7, 49 + index * 9, 177 - index * 5


def marker(index):
    red, green, blue = color(index)
    return f'\033[H\033[48;2;{red};{green};{blue}m      \033[0m '.encode()


def sink(load):
    """Ordinary raw PTY guest. No local echo, desktop hooks or display connection."""
    tty.setraw(0)
    with open('delivery', 'x', buffering=1) as log:
        os.write(1, b'history\r\n' * 10100 + b'\033[2J' + marker(0) + b'ready')
        received = b''
        bursts = 0
        next_redraw = None
        stop_redraw = None
        while True:
            delay = None if next_redraw is None else max(0, next_redraw - NOW()) / 1e9
            if select.select([0], [], [], delay)[0]:
                key = os.read(0, 1)
                if not key:
                    return
                stamp = NOW()
                print(stamp, key.hex(), bursts, file=log)
                if key == b'x':  # Readiness challenge: deliberately no output.
                    continue
                received += key
                os.write(1, marker(len(received)) + b'echo:' + received)
                if len(received) == len(KEYS):
                    next_redraw = None
                elif load != 'quiet' and stop_redraw is None:
                    next_redraw = stamp
                    stop_redraw = stamp + 3_000 * NS
            if next_redraw is not None and NOW() >= next_redraw:
                bursts += 1
                row = f'{bursts:08} '.encode() + b'moving ' * 8
                os.write(1, b''.join(f'\033[{n};1H'.encode() + row for n in range(2, 16)))
                # Do not replay a backlog of timers after PTY backpressure.
                next_redraw = NOW() + (3 * NS if load == 'redraw' else 0)
                if next_redraw >= stop_redraw:
                    next_redraw = None


def locate(screen):
    """Locate the solid calibration strip without depending on font or toolbar geometry."""
    from Xlib import X
    pixels = screen.root.get_image(0, 0, 1440, 900, X.ZPixmap, 0xffffffff).data
    needle = bytes(reversed(color(0)))
    at = pixels.find(needle)
    while at >= 0:
        # Wider than the tab preview; never time a thumbnail.
        if at % 4 == 0 and all(pixels[p:p+3] == needle for p in range(at, at + 160, 4)):
            y, x = divmod(at // 4, 1440)
            return x + 4, y + 2
        at = pixels.find(needle, at + 1)


def drive(binary, pane, load):
    from accessibility import capture_desktop, focus_window, private_screen, wait_for
    from Xlib import X, XK
    from Xlib.ext import xtest

    def snapshot():
        return json.loads(sp.check_output([binary.with_name('gentrix'), 'list'], timeout=3))[0]

    with private_screen() as screen:
        conn = screen.conn
        codes = {key: conn.keysym_to_keycode(XK.string_to_keysym(key)) for key in 'x' + KEYS}
        assert all(codes.values())

        def inject(key):
            actual = NOW()
            xtest.fake_input(conn, X.KeyPress, codes[key])
            xtest.fake_input(conn, X.KeyRelease, codes[key])
            conn.flush()
            return actual

        start = NOW()
        desk = sp.Popen([binary], stdin=sp.DEVNULL, stdout=sp.DEVNULL)
        try:
            window = focus_window(screen, 'Gentrix · ')
            x, y = wait_for(lambda: locate(screen), 'first visible guest marker')
            visible = NOW()
            wait_for(lambda: snapshot()['grants']['writer']['owner'], 'writer grant')
            assert conn.get_input_focus().focus == window
            palette = {bytes(reversed(color(i))): i for i in range(len(KEYS) + 1)}

            def read_pixel():
                return palette.get(screen.root.get_image(x, y, 1, 1, X.ZPixmap, 0xffffffff).data[:3])

            challenge = inject('x')
            log = Path('delivery')
            wait_for(lambda: log.stat().st_size, 'raw non-echoed challenge delivery')
            assert read_pixel() == 0
            assert sp.check_output([binary.with_name('gentrix'), 'capture', pane], timeout=3).strip() == b'ready'
            # No waits for the child, RPC or a preceding color between injections.
            base = NOW() + 10 * NS
            planned = [base + i * PERIOD for i in range(len(KEYS))]
            sent = []
            seen = {}
            deadline = planned[-1] + 2_000 * NS
            longest_gap = 0
            last_sample = NOW()
            last_index = 0
            while NOW() < deadline:
                while len(sent) < len(KEYS) and NOW() >= planned[len(sent)]:
                    sent.append(inject(KEYS[len(sent)]))
                index = read_pixel()
                sampled = NOW()
                longest_gap = max(longest_gap, sampled - last_sample)
                last_sample = sampled
                if index:
                    assert last_index <= index <= len(sent), ('stale or unsent echo', last_index, index)
                    last_index = index
                    seen.setdefault(index, sampled)
                    if index == len(KEYS):
                        break
                time.sleep(.001)
            capture_desktop(screen, '.' + load + '.png')
            assert desk.poll() is None and conn.get_input_focus().focus == window
            assert snapshot()['target']['pane'] == pane
            receipts = [line.split() for line in log.read_text().splitlines()]
            delivered = bytes.fromhex(''.join(row[1] for row in receipts))
            assert challenge <= int(receipts[0][0]) <= base
            records = []
            for i, (plan, issue) in enumerate(zip(planned, sent, strict=True), 1):
                observed = seen.get(i)
                record = dict(key=KEYS[i-1], planned=plan-base, injected=issue-base, received=None, redraws=None,
                              pixel=None if observed is None else observed-base)
                if i < len(receipts) and delivered[i] == ord(KEYS[i-1]):
                    arrived = int(receipts[i][0])
                    assert issue <= arrived and (observed is None or arrived <= observed)
                    record.update(received=arrived-base, redraws=int(receipts[i][2]))
                records.append(record)
            print(json.dumps(dict(load=load, unit='ns', clientToSampledMarker=visible-start,
                                  clientToSilentReceipt=int(receipts[0][0])-start, sampleGapMax=longest_gap,
                                  missed=len(sent)-len(seen), deadline=deadline-base, events=records)), flush=True)
            assert delivered == ('x' + KEYS).encode(), ('sink delivery', delivered, 'sent', len(sent))
            assert (int(receipts[-1][2]) > 0) == (load != 'quiet')
            assert len(KEYS) in seen, 'final echo not visible by the two-second deadline'
            assert len(seen) > 1, 'no intermediate echo sampled'
        finally:
            stop(desk)


@unittest.skipUnless(os.environ.get('GENTRIX_TEST_PIXELS') == '1', 'requires Xvfb, XTest, xauth and Python Xlib')
class VisibleEcho(LocalDesk):
    def exercise(self, load):
        pane = self.cli('open', '--grid', '120x40', '--', sys.executable, '-B', HERE, '--sink', load)
        self.cli('wait-output', pane, '5', '--screen', 'ready')
        before = self.status(pane)
        env = dict(self.env, QT_QPA_PLATFORM='xcb', LIBGL_ALWAYS_SOFTWARE='1', GSETTINGS_BACKEND='memory',
                   TMPDIR=str(self.root), PATH=os.environ['PATH'], PYTHONPATH=os.environ.get('PYTHONPATH', ''))
        if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
            env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
        sp.run([sys.executable, '-B', HERE, '--drive', self.bin / 'gentrix-qt', pane, load],
               cwd=self.root, env=env, timeout=20, check=True)
        after = self.status(pane)
        for key in ('target', 'pid', 'size'):
            self.assertEqual(after[key], before[key])
        self.assertEqual(after['grants']['writer']['generation'], '1')
        self.assertEqual(self.cli('capture', pane).splitlines()[0].strip(), 'echo:' + KEYS)
        received = (self.root / 'delivery').read_text().splitlines()
        self.assertEqual([int(row.split()[1], 16) for row in received], list(('x' + KEYS).encode()))

    def test_silent_challenge_and_visible_echo(self):
        self.exercise('quiet')

    def test_visible_echo_during_continuous_redraw(self):
        self.exercise('redraw')

    def test_visible_echo_during_unpaced_output(self):
        self.exercise('flood')


if __name__ == '__main__':
    if sys.argv[1:2] == ['--sink']:
        sink(sys.argv[2])
    elif sys.argv[1:2] == ['--drive']:
        drive(Path(sys.argv[2]), *sys.argv[3:])
    else:
        unittest.main(verbosity=2)
