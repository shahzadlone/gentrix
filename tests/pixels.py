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

from package import IsolatedHome, offline
from runtime import BIN, LocalDesk, stop, until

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


def locate(screen, index=0):
    """Locate the solid calibration strip without depending on font or toolbar geometry."""
    from Xlib import X
    pixels = screen.root.get_image(0, 0, 1440, 900, X.ZPixmap, 0xffffffff).data
    needle = bytes(reversed(color(index)))
    at = pixels.find(needle)
    while at >= 0:
        # Wider than the tab preview; never time a thumbnail.
        if at % 4 == 0 and all(pixels[p:p+3] == needle for p in range(at, at + 160, 4)):
            y, x = divmod(at // 4, 1440)
            return x + 4, y + 2
        at = pixels.find(needle, at + 1)


def keyboard(conn, keys):
    from Xlib import X, XK
    from Xlib.ext import xtest
    codes = {key: [conn.keysym_to_keycode(XK.string_to_keysym(part)) for part in key.split('+')] for key in keys}
    assert all(all(chord) for chord in codes.values())

    def inject(key):
        actual = NOW()
        for code in codes[key]:
            xtest.fake_input(conn, X.KeyPress, code)
        for code in reversed(codes[key]):
            xtest.fake_input(conn, X.KeyRelease, code)
        conn.flush()
        return actual
    return inject


def inventory(binary):
    return json.loads(sp.check_output([binary.with_name('gentrix'), 'list'], timeout=3))


def snapshot(binary):
    row, = inventory(binary)
    return row


def drive(binary, pane, load):
    from accessibility import capture_desktop, focus_window, private_screen, wait_for
    from Xlib import X
    with private_screen() as screen:
        conn = screen.conn
        inject = keyboard(conn, 'x' + KEYS)

        start = NOW()
        desk = sp.Popen([binary], stdin=sp.DEVNULL, stdout=sp.DEVNULL)
        try:
            window = focus_window(screen, 'Gentrix · ')
            x, y = wait_for(lambda: locate(screen), 'first visible guest marker')
            visible = NOW()
            def writers():
                jobs = inventory(binary)
                assert len(jobs) == (30 if load == 'siblings' else 1)
                if all(job['grants']['writer']['owner'] for job in jobs):
                    return {job['target']['pane']: job['grants'] for job in jobs}
            initial = wait_for(writers, 'writer grants on the live desk')
            assert pane in initial and conn.get_input_focus().focus == window
            palette = {bytes(reversed(color(i))): i for i in range(len(KEYS) + 1)}

            def read_pixel():
                return palette.get(screen.root.get_image(x, y, 1, 1, X.ZPixmap, 0xffffffff).data[:3])

            challenge = inject('x')
            log = Path('delivery')
            wait_for(lambda: log.stat().st_size, 'raw non-echoed challenge delivery')
            assert read_pixel() == 0
            assert sp.check_output([binary.with_name('gentrix'), 'capture', pane], timeout=3).strip() == b'ready'
            if load == 'siblings':
                with open('go', 'wb', buffering=0) as gate:
                    gate.write(b's' * 29)
                wait_for(lambda: all(Path(f'active-{i}').exists() for i in range(29)), '29 printing PTYs')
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
            assert writers() == initial, 'lost or changed input/size owner'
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
            assert (int(receipts[-1][2]) > 0) == (load in ('redraw', 'flood'))
            if load == 'siblings':
                # Every background writer must have progressed during this exact input interval.
                Path('finish').touch()
                for n in range(29):
                    def finished():
                        path = Path(f'complete-{n}')
                        return path.read_text() if path.exists() else None
                    stamps = list(map(int, wait_for(finished, f'log {n} completion').split()))
                    assert any(sent[0] < t < sent[-1] for t in stamps), ('inactive log', n)
            assert len(KEYS) in seen, 'final echo not visible by the two-second deadline'
            assert len(seen) > 1, 'no intermediate echo sampled'
        finally:
            stop(desk)


def change_display(binary):
    from accessibility import capture_desktop, focus_window, private_screen, wait_for
    from Xlib import X, error
    from Xlib.ext import randr

    with private_screen() as screen:
        root, conn = screen.root, screen.conn
        resources = root.xrandr_get_screen_resources()
        output, = resources.outputs
        crtc = conn.xrandr_get_output_info(output, resources.config_timestamp).crtc
        original = conn.xrandr_get_crtc_info(crtc, resources.config_timestamp).mode
        width, height = 960, 600
        mode = next((m.id for m in resources.modes if (m.width, m.height) == (width, height)), None)
        if not mode:
            name = 'gentrix-small'
            timing = dict(id=0, width=width, height=height, dot_clock=45250000, h_sync_start=1000,
                          h_sync_end=1096, h_total=1232, h_skew=0, v_sync_start=603, v_sync_end=609,
                          v_total=624, name_length=len(name), flags=0)
            mode = root.xrandr_create_mode(timing, name).mode
            conn.xrandr_add_output_mode(output, mode)

        def switch(target):
            timestamp = root.xrandr_get_screen_resources().config_timestamp
            result = conn.xrandr_set_crtc_config(crtc, timestamp, 0, 0, target, randr.Rotate_0, [output])
            assert result.status == randr.SetConfigSuccess, result

        def fits(window):
            box = window.get_geometry()
            return 0 <= box.x <= width - box.width and 0 <= box.y <= height - box.height

        search = 'Control_L+Shift_L+p'
        inject = keyboard(conn, ['a', 'b', 'k', search, 'Escape'])
        desk = sp.Popen([binary], stdin=sp.DEVNULL, stdout=sp.DEVNULL)
        try:
            window = focus_window(screen, 'Gentrix · ')
            wait_for(lambda: snapshot(binary)['grants']['writer']['owner'], 'writer grant')
            initial = snapshot(binary)
            window.configure(x=405, y=212)
            conn.sync()
            inject('a')
            wait_for(lambda: Path('delivery').stat().st_size, 'initial guest byte')
            inject(search)
            dialog = focus_window(screen, 'Search · Local')
            dialog.configure(x=545, y=320)
            conn.sync()
            inject('k')
            assert not fits(window) and not fits(dialog)
            switch(mode)
            root.xrandr_set_screen_size(width, height, 254, 159)
            conn.sync()
            assert (root.get_geometry().width, root.get_geometry().height) == (width, height)
            wait_for(lambda: fits(window) and fits(dialog), 'desk and Search reachable on the smaller display')
            assert conn.get_input_focus().focus == dialog
            capture_desktop(screen, '.smaller-display.png')
            inject('Escape')
            def closed():
                try:
                    return dialog.get_attributes().map_state != X.IsViewable
                except error.BadWindow:
                    return True
            wait_for(closed, 'close original Search')
            focus_window(screen, 'Gentrix · ')
            prior = window.get_geometry()
            root.xrandr_set_screen_size(1440, 900, 381, 238)
            switch(original)
            conn.sync()
            inject('b')
            wait_for(lambda: len(Path('delivery').read_text().splitlines()) == 2, 'second guest byte')
            final = window.get_geometry()
            assert (prior.x, prior.y, prior.width, prior.height) == (final.x, final.y, final.width, final.height)
            assert conn.get_input_focus().focus == window
            after = snapshot(binary)
            for field in ('pid', 'target', 'size', 'grants'):
                assert after[field] == initial[field], field
        finally:
            stop(desk)


def run_private(home, env, *args):
    env = dict(env, QT_QPA_PLATFORM='xcb', LIBGL_ALWAYS_SOFTWARE='1', GSETTINGS_BACKEND='memory',
               TMPDIR=str(home), PATH=os.environ['PATH'], PYTHONPATH=os.environ.get('PYTHONPATH', ''))
    if capture := os.environ.get('GENTRIX_QT_CAPTURE'):
        env['GENTRIX_QT_CAPTURE'] = str(Path(capture).resolve())
    sp.run([sys.executable, '-B', HERE, *args], cwd=home, env=env, timeout=25, check=True)


needs_display = unittest.skipUnless(os.environ.get('GENTRIX_TEST_PIXELS') == '1',
                                    'requires Xvfb, XTest, xauth and Python Xlib')


@needs_display
class VisibleEcho(LocalDesk):
    def exercise(self, load):
        pane = self.cli('open', '--grid', '120x40', '--', sys.executable, '-B', HERE, '--sink', load)
        self.cli('wait-output', pane, '5', '--screen', 'ready')
        before = self.status(pane)
        run_private(self.root, self.env, '--drive', self.bin / 'gentrix-qt', pane, load)
        after = self.status(pane)
        for key in ('target', 'pid', 'size'):
            self.assertEqual(after[key], before[key])
        self.assertEqual(after['grants']['writer']['generation'], '1')
        self.assertEqual(self.cli('capture', pane).splitlines()[0].strip(), 'echo:' + KEYS)
        received = (self.root / 'delivery').read_text().splitlines()
        self.assertEqual([int(row.split()[1], 16) for row in received], list(('x' + KEYS).encode()))

    def test_display_shrinks_while_search_has_focus_then_expands_without_resizing_guest(self):
        pane = self.cli('open', '--grid', '240x40', '--', sys.executable, '-B', HERE, '--sink', 'quiet')
        self.cli('wait-output', pane, '5', '--screen', 'ready')
        run_private(self.root, self.env, '--display', self.bin / 'gentrix-qt')
        self.assertEqual(self.cli('capture', pane).strip(), 'echo:ab')
        self.assertEqual([row.split()[1] for row in (self.root / 'delivery').read_text().splitlines()], ['61', '62'])

    def test_silent_challenge_and_visible_echo(self):
        self.exercise('quiet')

    def test_visible_echo_during_continuous_redraw(self):
        self.exercise('redraw')

    def test_visible_echo_during_unpaced_output(self):
        self.exercise('flood')

    def test_foreground_with_29_busy_tabs_and_a_stalled_rescue_reader(self):
        pane = self.cli('open', '--grid', '120x40', '--', sys.executable, '-B', HERE, '--sink', 'quiet')
        self.cli('wait-output', pane, '5', '--screen', 'ready')
        os.mkfifo(self.root / 'go')
        gate = os.open(self.root / 'go', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, gate)
        log = r'''
import os, select, sys, time, tty
n = sys.argv[1]
tty.setraw(0)
os.write(1, b'waiting for output')
os.read(os.open('go', os.O_RDONLY), 1)
stamps = []
end = time.monotonic() + 6
while time.monotonic() < end and not os.path.exists('finish'):
    if select.select([0], [], [], 0)[0]:
        raise RuntimeError('input reached a hidden terminal')
    os.write(1, (f'\r\nlog {n} burst {len(stamps)} ' + 'data ' * 10).encode() * 16)
    stamps.append(time.monotonic_ns())
    if len(stamps) == 1:
        open('active-' + n, 'x').close()
    time.sleep(.005)
os.write(1, f'\r\ndone-{n}\r\n'.encode())
with open('complete-' + n, 'x') as record:
    print(*stamps, file=record)
if os.read(0, 1):
    raise RuntimeError('late input reached a hidden terminal')
'''
        logs = [self.cli('open', '--', sys.executable, '-S', '-c', log, str(i)) for i in range(29)]
        before = {row['target']['pane']: row for row in json.loads(self.cli('list'))}
        fd, observer = self.attach(logs[0], '--read-only')
        until(fd, b'waiting for output')
        # Leave the outer terminal unread for the entire scheduled run.
        run_private(self.root, self.env, '--drive', self.bin / 'gentrix-qt', pane, 'siblings')
        until(fd, b'done-0')
        os.write(fd, b'\x1d')
        self.assertEqual(observer.wait(timeout=4), 0)
        after = {row['target']['pane']: row for row in json.loads(self.cli('list'))}
        self.assertEqual(after.keys(), before.keys())
        for key, prior in before.items():
            for field in ('pid', 'target', 'size'):
                self.assertEqual(after[key][field], prior[field])
            self.assertIsNone(after[key]['exit'])
            self.assertEqual(after[key]['grants']['size'], prior['grants']['size'])
            self.assertEqual(after[key]['grants']['writer'], {'owner': None, 'generation': '1'})
        for n, key in enumerate(logs):
            self.assertIn(f'done-{n}', self.cli('capture', key))
        self.assertEqual(self.cli('capture', pane).strip(), 'echo:' + KEYS)


def mapped_window(screen, pid):
    # The title identifying the current tab is set *after* inventory arrives.
    # Observe the first top-level map independently of the workspace title.
    from Xlib import X, Xatom, error
    prop = screen.conn.intern_atom('_NET_WM_PID')
    for window in screen.root.query_tree().children:
        try:
            owner = window.get_full_property(prop, Xatom.CARDINAL)
            if owner and owner.value[0] == pid and window.get_attributes().map_state == X.IsViewable:
                return window
        except error.BadWindow:
            continue


def startup(binary):
    from accessibility import capture_desktop, private_screen, wait_for
    from Xlib import X
    from threading import Thread

    def answer(n, expression):
        # Execute in the real interactive /bin/sh, not the harness. Replacing
        # the first row distinguishes a computed answer from local key echo.
        return f"printf '\\033[2J{marker(n).decode()}result:%s\\n' \"$(({expression}))\""

    rc = Path.cwd() / 'interactive.sh'
    os.mkfifo('shell-start', 0o600)
    rc.write_text(f'''echo "$$" >shell-start
PS1='probe> '
a() {{ {answer(1, '11 * 37')}; }}
b() {{ {answer(2, '29 * 13')}; }}
printf '{marker(0).decode()}interactive\\n'
''')
    marks = {}

    def shell_started():
        # Existence is a phase marker, not evidence the service can answer.
        paths = {key: Path('gentrix', file) for key, file in (
            ('startupLock', 'gentrix-node.startup'), ('keeperSocket', 'gentrix-keeper.sock'),
            ('nodeSocket', 'gentrix-node.sock'))}
        with os.fdopen(os.open('shell-start', os.O_RDWR), 'r') as pipe:
            deadline = NOW() + 10_000 * NS
            while NOW() < deadline:
                for key, path in paths.items():
                    if key not in marks and path.exists():
                        marks[key] = NOW()
                if select.select([pipe], [], [], .002)[0]:
                    marks['pid'] = int(pipe.readline())
                    marks['shellInit'] = NOW()
                    return

    with private_screen() as screen:
        offline()  # This subprocess and its descendants only; X11 uses a Unix socket.
        inject = keyboard(screen.conn, ['a', 'b', 'Return'])
        Thread(target=shell_started, daemon=True).start()
        original = None
        for i, (mode, command, expected) in enumerate([('cold', 'a', '407'), ('reattach', 'b', '377')]):
            start = NOW()
            desk = sp.Popen([binary], env=dict(os.environ, ENV=str(rc)), stdin=sp.DEVNULL, stdout=sp.DEVNULL)
            try:
                window = wait_for(lambda: mapped_window(screen, desk.pid), 'first mapped Qt window')
                mapped = NOW()
                window.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
                screen.conn.sync()
                x, y = wait_for(lambda: locate(screen, i), 'pre-challenge viewport: ' + mode)
                viewport = NOW()
                wait_for(lambda: snapshot(binary)['grants']['writer']['owner'], 'writer grant')
                row = snapshot(binary)
                assert row['grants']['writer']['generation'] == str(i + 1)
                assert row['pid'] == marks['pid'] and Path(f"/proc/{row['pid']}/exe").samefile('/bin/sh')
                if original is None:
                    original = row
                assert all(original[k] == row[k] for k in ('target', 'pid', 'size'))
                assert screen.conn.get_input_focus().focus == window
                inject(command)
                challenge = inject('Return')
                wanted = bytes(reversed(color(i + 1)))
                wait_for(lambda: screen.root.get_image(x, y, 1, 1, X.ZPixmap, 0xffffffff).data[:3] == wanted,
                         'computed answer color: ' + mode)
                observed = NOW()
                text = sp.check_output([binary.with_name('gentrix'), 'capture', row['target']['pane']], timeout=3)
                assert text.strip().splitlines()[0] == ('result:' + expected).encode(), text
                capture_desktop(screen, '.' + mode + '.png')
                # Linux stat fields 12,14,15: major faults and userspace/kernel CPU.
                fields = Path(f'/proc/{desk.pid}/stat').read_bytes().rsplit(b')', 1)[1].split()
                cpu = (int(fields[11]) + int(fields[12])) * 1_000_000_000 // os.sysconf('SC_CLK_TCK')
                phases = {} if i else {k: v - start for k, v in marks.items() if k != 'pid'}
                print(json.dumps(dict(load=mode, unit='ns', windowObserved=mapped-start,
                                      phases=phases, clientCpu=cpu, majorFaults=int(fields[9]),
                                      clientToSampledMarker=viewport-start, enter=challenge-start,
                                      clientToSampledAnswer=observed-start, result=expected)), flush=True)
            finally:
                stop(desk)
            wait_for(lambda: snapshot(binary)['grants']['writer']['owner'] is None, 'writer release')


def settings_only(binary):
    from accessibility import focus_window, private_screen
    with private_screen() as screen:
        offline()
        with sp.Popen([binary, '--settings']) as dialog:
            try:
                focus_window(screen, 'Gentrix · Settings only')
                keyboard(screen.conn, ['Escape'])('Escape')
                assert dialog.wait(timeout=4) == 0
            finally:
                stop(dialog)


@needs_display
class Startup(IsolatedHome):
    def test_settings_only_closes_without_creating_a_profile_or_starting_services(self):
        self.prepare(BIN / 'gentrix')
        run_private(self.home, self.env, '--settings', self.cli.with_name('gentrix-qt'))
        self.assertFalse((self.home / '.config/gentrix/gentrix.toml').exists())
        self.assertFalse((self.home / 'gentrix').exists())
        self.assertFalse((self.home / '.local/state/gentrix').exists())

    def test_first_launch_and_reattach_in_same_home(self):
        self.prepare(BIN / 'gentrix')
        run_private(self.home, self.env, '--startup', self.cli.with_name('gentrix-qt'))
        last, = json.loads(self.gx('list'))
        self.assertIsNone(last['exit'])
        self.assertIsNone(last['grants']['writer']['owner'])
        self.assertEqual(last['grants']['writer']['generation'], '2')


if __name__ == '__main__':
    if sys.argv[1:2] == ['--startup']:
        startup(Path(sys.argv[2]))
    elif sys.argv[1:2] == ['--settings']:
        settings_only(Path(sys.argv[2]))
    elif sys.argv[1:2] == ['--display']:
        change_display(Path(sys.argv[2]))
    elif sys.argv[1:2] == ['--sink']:
        sink(sys.argv[2])
    elif sys.argv[1:2] == ['--drive']:
        drive(Path(sys.argv[2]), *sys.argv[3:])
    else:
        unittest.main(verbosity=2)
