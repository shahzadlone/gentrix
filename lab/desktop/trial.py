"""Private Xvfb (or nested Weston) only. Run each client twice on a fresh local profile pair."""
import argparse
import json
import os
from pathlib import Path
import queue
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from time import monotonic, sleep

from PIL import Image, ImageChops
from Xlib import X, display
from Xlib.ext import xtest

HERE = Path(__file__).resolve().parent
PAGE = (HERE / 'page.html').read_bytes()
ROLES = ('work', 'review')
MINT = (65, 229, 140)
BLUE = (118, 183, 255)


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path not in ('/work', '/review'):
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)

    def do_POST(self):
        size = int(self.headers.get('Content-Length', 0))
        if self.path != '/report' or not 0 < size < 4096:
            self.send_error(400)
            return
        report = json.loads(self.rfile.read(size))
        self.server.events.put(report)
        self.send_response(204)
        self.end_headers()


def send(proc, command):
    print(command, file=proc.stdin, flush=True)


def receive(proc, messages):
    for line in proc.stdout:
        messages.put(line.rstrip('\n'))
    messages.put(None)


def launch(command, env, log):
    proc = subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=log, text=True, start_new_session=True)
    proc.messages = queue.Queue()
    threading.Thread(target=receive, args=(proc, proc.messages), daemon=True).start()
    return proc


def reply(proc, expected):
    deadline = monotonic() + 6
    while (remaining := deadline - monotonic()) > 0:
        try:
            line = proc.messages.get(timeout=remaining)
        except queue.Empty:
            break
        if line is None:
            raise RuntimeError(f'client stdout closed waiting for {expected}')
        if line == expected or (expected == 'grid' and line.startswith('grid ')):
            return line
        raise RuntimeError(f'expected {expected}, received {line!r}')
    raise TimeoutError(f'no {expected} acknowledgment')


def stop(proc):
    if proc.poll() is None:
        try:
            send(proc, 'quit')
            proc.wait(timeout=4)
        except (BrokenPipeError, subprocess.TimeoutExpired):
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=2)
    proc.stdin.close()
    proc.stdout.close()
    if proc.returncode:
        raise RuntimeError(f'{proc.args[0]} exited {proc.returncode}')


def resources(pid):
    # Chromium can prevent reading renderer smaps. Never present a partial PSS as a total.
    todo = [pid]
    seen = set()
    rss = pss = denied = 0
    while todo:
        child = todo.pop()
        if child in seen:
            continue
        root = Path('/proc') / str(child)
        try:
            for path in (root / 'task').glob('*/children'):
                todo.extend(map(int, path.read_text().split()))
            status = (root / 'status').read_text()
            resident = re.search(r'^VmRSS:\s+(\d+)', status, re.M)
            if not resident:
                continue
            seen.add(child)
            rss += int(resident[1])
            data = (root / 'smaps_rollup').read_text()
            pss += int(re.search(r'^Pss:\s+(\d+)', data, re.M)[1])
        except (ProcessLookupError, FileNotFoundError, PermissionError):
            denied += 1
    return dict(processes=len(seen), rss_sum_mib=round(rss / 1024, 1),
                pss_mib=None if denied else round(pss / 1024, 1), unreadable=denied)


class Screen:
    def __init__(self, name):
        if not re.fullmatch(r':[1-9]\d{2,}', name) or name == os.environ.get('DISPLAY'):
            raise ValueError('use a dedicated Xvfb display numbered 100+; never your own desktop')
        self.conn = display.Display(name)
        self.root = self.conn.screen().root
        screen = self.root.get_geometry()
        if (screen.width, screen.height, screen.depth) != (1100, 680, 24):
            raise ValueError('expected dedicated 1100x680x24 framebuffer')

    def grab(self, x=0, y=0, w=1100, h=680):
        data = self.root.get_image(x, y, w, h, X.ZPixmap, 0xffffffff)
        return Image.frombytes('RGB', (w, h), data.data, 'raw', 'BGRX')

    def click(self, x, y):
        xtest.fake_input(self.conn, X.MotionNotify, x=x, y=y)
        self.conn.sync()
        # Let the nested compositor send pointer enter before button down.
        sleep(.04)
        for event in (X.ButtonPress, X.ButtonRelease):
            xtest.fake_input(self.conn, event, 1)
            self.conn.sync()
            sleep(.025)

    def colors(self, y, points):
        row = self.grab(0, y, 1100, 1)
        return all(max(abs(a - b) for a, b in zip(row.getpixel((x, 0)), target)) <= 5
                   for x, target in points.items())

    def terminal(self):
        # The private screen is empty before launch. Look for mint glyphs, not a window event.
        r, g, _ = self.grab(0, 482, 520, 120).split()
        return ImageChops.subtract(g, r).getextrema()[1] > 75

    def echo_pixels(self):
        return self.grab(0, 555, 500, 115).tobytes()


def until(predicate, description):
    deadline = monotonic() + 6
    while not predicate():
        if monotonic() >= deadline:
            raise TimeoutError(description)
        sleep(.004)


def elapsed(start):
    return round(1000 * (monotonic() - start), 1)


def position_gpui(conn):
    """Stand in for the absent WM: the probes use root coordinates, not window coordinates."""
    def placed():
        for win in conn.screen().root.query_tree().children:
            if win.get_attributes().map_state == X.IsViewable and win.get_geometry().width >= 800:
                win.configure(x=0, y=0)
                win.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
                conn.sync()
                return True
        return False

    until(placed, 'missing GPUI top-level')


def exercise(screen, server, env, command, pty, log, output, restart, test_sidecar):
    result = {'restart': restart}
    events = server.events = queue.Queue()
    history = []

    def event(kind, role=None):
        deadline = monotonic() + 6
        while (remaining := deadline - monotonic()) > 0:
            try:
                report = events.get(timeout=remaining)
            except queue.Empty:
                break
            history.append(report)
            if report['state'] != [report['role']] * 2:
                raise AssertionError(('shared storage', report))
            if report['event'] == kind and (role is None or report['role'] == role):
                return report
            if report['event'] != 'resize':
                raise AssertionError(('unexpected report', report))
        raise TimeoutError(f'missing {kind} {role}')

    def issue(message):
        send(app, message)
        reply(app, message.partition(' ')[0])

    initial = {100: MINT, 535: MINT, 565: BLUE, 900: BLUE}
    resized = {100: MINT, 625: MINT, 675: BLUE, 900: BLUE}
    until(lambda: not screen.terminal(), 'previous terminal still visible')
    # The same shell survives both clients. Leave a line incomplete across the first shutdown.
    if not restart:
        send(pty, 'start')
        pty.grid = reply(pty, 'grid')
        pty.shell_pid = re.search(r'pid (\d+)\|', pty.grid)[1]
    start = monotonic()
    app = launch(command, env, log)
    try:
        issue(pty.grid)
        until(screen.terminal, 'terminal glyphs missing')
        result['shell_ms'] = elapsed(start)
        result['shell'] = resources(app.pid)
        if env.get('GENTRIX_SCENE') == 'classic' and 'DISPLAY' in env:
            position_gpui(screen.conn)
        start = monotonic()
        issue('open')
        until(lambda: screen.colors(5, initial), 'missing initial page pixels')
        result['pages_ms'] = elapsed(start)
        pages = [event('ready'), event('ready')]
        assert sorted(p['role'] for p in pages) == sorted(ROLES), pages
        for p in pages:
            assert p['before'] == ([p['role']] * 2 if restart else [None, None]), p
        result['profiles'] = True
        sleep(.2)
        result['pages'] = resources(app.pid)
        if restart:
            if test_sidecar:
                screen.click(450, 210)
                assert event('click', 'work')['draft']
                issue('lose-browser')
                until(lambda: not screen.colors(5, {100: MINT}) and not screen.colors(5, {900: BLUE}),
                      'stale page after CEF termination')
                assert screen.terminal(), 'shell disappeared with CEF'
            previous = screen.echo_pixels()
            send(pty, 'finish')
            finished = reply(pty, 'grid')
            assert finished.endswith('|still here  /  ' + pty.shell_pid + '.' * 12 + '|$ '), finished
            issue(finished)
            until(lambda: screen.echo_pixels() != previous, 'shell did not paint after restart')
            if test_sidecar:
                screen.grab().save(output / 'browser-loss.png')
                result['survived_sidecar_loss'] = True
            result['same_shell'] = True
            return result

        # Hit the same pixels before, during and after the overlay, on both live documents.
        drafts = {}
        for role, x in zip(ROLES, (450, 610)):
            screen.click(x, 210)
            p = event('click', role)
            assert p['clicks'] == 1 and p['draft'] and p['actions'] == 0, p
            drafts[role] = p
        issue('overlay')
        until(lambda: screen.colors(185, {415: MINT, 685: MINT}), 'overlay not visible across seam')
        screen.grab().save(output / 'overlay.png')
        for x in (450, 610):
            screen.click(x, 210)
            reply(app, 'blocked')
        issue('clear')
        until(lambda: not screen.colors(185, {415: MINT, 685: MINT}), 'overlay not dismissed')
        issue('act')
        p = event('action', 'work')
        assert p['actions'] == 1 and p['clicks'] == 1 and p['id'] == drafts['work']['id'], p
        result['overlay_and_action'] = True
        start = monotonic()
        issue('split')
        until(lambda: screen.colors(5, resized), 'split did not move')
        result['split_ms'] = elapsed(start)
        send(pty, 'draft')
        pty.grid = reply(pty, 'grid')
        assert pty.grid.endswith("$ printf 'still here  /  %s"), pty.grid
        previous = screen.echo_pixels()
        issue(pty.grid)
        until(lambda: screen.echo_pixels() != previous, 'unsent draft did not paint')
        # End-to-end controller -> PTY echo -> client -> virtual framebuffer, not key-to-photon.
        result['echo_ms'] = []
        for _ in range(12):
            previous = screen.echo_pixels()
            start = monotonic()
            send(pty, 'key')
            grid = reply(pty, 'grid')
            assert grid == pty.grid + '.', grid
            pty.grid = grid
            issue(grid)
            until(lambda: screen.echo_pixels() != previous, 'PTY echo did not paint')
            result['echo_ms'].append(elapsed(start))
        issue('park')
        until(lambda: not screen.colors(5, {100: MINT}) and not screen.colors(5, {900: BLUE}), 'park did not hide pages')
        sleep(.1)
        start = monotonic()
        issue('recover')
        until(lambda: screen.colors(5, resized), 'recover did not restore pages')
        result['recover_ms'] = elapsed(start)
        for role, x, width in zip(ROLES, (450, 725), (650, 450)):
            screen.click(x, 210)
            p = event('click', role)
            assert p['clicks'] == 2 and p['width'] == width, p
            assert p['actions'] == int(role == 'work'), p
            assert p['draft'] == drafts[role]['draft'] and p['id'] == drafts[role]['id'], p
        result['drafts'] = True
        screen.grab().save(output / 'recovered.png')
        return result
    except Exception:
        screen.grab().save(output / 'failed.png')
        print('Partial:', result, history, list(events.queue), file=sys.stderr)
        raise
    finally:
        stop(app)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--screen', required=True, help='private 1100x680x24 Xvfb, not DISPLAY')
    parser.add_argument('--wayland', help='private nested Weston socket, no XWayland')
    parser.add_argument('--pty', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--rounds', type=int, choices=range(1, 101), metavar='1..100', default=1)
    parser.add_argument('clients', nargs='+', choices=['gtk', 'electron', 'qt', 'rune', 'gpui'])
    args = parser.parse_args()
    if not __debug__:
        parser.error('run without -O; assertions are part of the experiment')
    commands = {
        'gtk': shlex.split(os.environ.get('TRIAL_GTK', sys.executable)) + [str(HERE / 'gtk_trial.py')],
        'electron': [os.environ.get('TRIAL_ELECTRON', 'electron'), str(HERE / 'electron.cjs')],
        'qt': [os.environ.get('TRIAL_QT', 'qt-trial')],
        'rune': [os.environ.get('TRIAL_RUNE', 'rune-trial')],
        'gpui': [os.environ.get('TRIAL_GPUI', 'gentrix-gpui')],
    }
    screen = Screen(args.screen)
    failures = []
    with ThreadingHTTPServer(('127.0.0.1', 0), Fixture) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        for i in range(args.rounds):
            offset = i % len(args.clients)
            for name in args.clients[offset:] + args.clients[:offset]:
                output = args.out / f'{i + 1}-{name}'
                output.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory() as tmp, (output / 'client.log').open('w') as log:
                    env = dict(os.environ, HOME=tmp, TRIAL_DIR=tmp, TRIAL_URL=f'http://127.0.0.1:{server.server_port}')
                    for key in ('XDG_CACHE_HOME', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_STATE_HOME', 'DISPLAY', 'WAYLAND_DISPLAY', 'WAYLAND_SOCKET'):
                        env.pop(key, None)
                    if args.wayland:
                        env.update(WAYLAND_DISPLAY=args.wayland, XDG_SESSION_TYPE='wayland', GDK_BACKEND='wayland', QT_QPA_PLATFORM='wayland')
                    else:
                        env.update(DISPLAY=args.screen, XDG_SESSION_TYPE='x11', GDK_BACKEND='x11', QT_QPA_PLATFORM='xcb')
                    if name == 'gpui':
                        env['GENTRIX_SCENE'] = 'classic'
                    else:
                        env['RUNE_UNIX_BACKEND'] = env['XDG_SESSION_TYPE']
                    pty = launch([str(args.pty.resolve())], env, log)
                    try:
                        sidecar = name in ('rune', 'gpui')
                        results = [exercise(screen, server, env, commands[name], pty, log, output, restart, sidecar)
                                   for restart in (False, True)]
                        (output / 'results.json').write_text(json.dumps(results, indent=2) + '\n')
                        print(output.name, results, flush=True)
                    except (AssertionError, RuntimeError, TimeoutError, OSError) as err:
                        failures.append(output.name)
                        print(output.name, repr(err), output / 'client.log', file=sys.stderr)
                    finally:
                        stop(pty)
        server.shutdown()
    if failures:
        sys.exit('Failed: ' + ', '.join(failures))


if __name__ == '__main__':
    main()
