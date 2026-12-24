"""Run after trial.py builds. Private display only; see research/desktop-trial.md."""
import argparse
import json
import os
import queue
import re
import shlex
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from time import monotonic, sleep

from Xlib import X, XK
from Xlib.ext import xtest

from trial import (BLUE, HERE, MINT, PAGE, Fixture, Screen, elapsed, launch,
                   position_gpui, reply, send, stop, until)

PAYLOAD = b'Gentrix local fixture: 74b8\n'
FEATURES = b'''<div style="position:fixed;bottom:6px;left:32px">
<a href="/release" style="color:white; margin-right:40px">Download release</a>
<a href="#" id="login" style="color:white">Sign in locally</a></div>
<script>
login.onclick=async e=>{e.preventDefault();await fetch('/login',{method:'POST'});login.textContent='Signed in';report('signed-in')};
draft.oninput=()=>report('input');
</script>'''


class Site(Fixture):
    def do_GET(self):
        if self.path == '/release':
            signed_in = 'member=demo' in self.headers.get('Cookie', '')
            self.send_response(200 if signed_in else 403)
            if signed_in:
                self.send_header('Content-Disposition', 'attachment; filename="release.txt"')
                self.send_header('Content-Type', 'application/octet-stream')
            self.end_headers()
            if signed_in:
                self.wfile.write(PAYLOAD)
        elif self.path in ('/work', '/review'):
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(PAGE + FEATURES)
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path == '/login':
            self.send_response(204)
            self.send_header('Set-Cookie', 'member=demo; HttpOnly; SameSite=Strict; Path=/')
            self.end_headers()
        elif self.path == '/report':
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size < 4096:
                self.send_error(400)
                return
            data = json.loads(self.rfile.read(size))
            self.server.events.put((data, 'member=demo' in self.headers.get('Cookie', '')))
            self.send_response(204)
            self.end_headers()
        else:
            self.send_error(404)


def boundary(screen):
    """Measure the visible seam, rejecting frames with either pane missing."""
    # Measure the seam independently of the window border (record edge coverage separately).
    row = screen.grab(8, 5, 1084, 1).tobytes()
    # Colour-managed surfaces can round by a level. Match two exact runs using each end pixel.
    left, right = row[:3], row[-3:]
    if any(abs(a-b) > 5 for a, b in zip(left + right, MINT + BLUE)):
        return None
    edge = row.find(right)
    if edge <= 0 or edge % 3:
        return None
    width = edge // 3
    return width + 8 if row == left * width + right * (1084-width) else None


def gpu_ticks(pid):
    """A positive DRM graphics-engine delta is evidence of GPU work, not proof of zero copy."""
    tasks, seen, clocks = [pid], set(), {}
    unreadable = 0
    while tasks:
        child = tasks.pop()
        if child in seen:
            continue
        seen.add(child)
        root = Path('/proc') / str(child)
        try:
            for children in (root/'task').glob('*/children'):
                tasks.extend(map(int, children.read_text().split()))
            for fd in (root/'fd').iterdir():
                try:
                    if not os.readlink(fd).startswith('/dev/dri/'):
                        continue
                    data = (root/'fdinfo'/fd.name).read_text()
                except FileNotFoundError:
                    continue
                identity = re.search(r'drm-client-id:\s+(\d+)', data)
                gfx = re.search(r'drm-engine-gfx:\s+(\d+) ns', data)
                if identity and gfx:
                    clocks[identity[1]] = int(gfx[1])
        except (PermissionError, ProcessLookupError, FileNotFoundError):
            unreadable += 1
    return clocks, unreadable


def exercise(screen, server, args, name, out):
    commands = {
        'gtk': shlex.split(os.environ.get('TRIAL_GTK', 'python3')) + [str(HERE / 'gtk_trial.py')],
        'electron': [os.environ.get('TRIAL_ELECTRON', 'electron'), str(HERE / 'electron.cjs')],
        'qt': [os.environ.get('TRIAL_QT', 'qt-trial')],
        'rune': [os.environ.get('TRIAL_RUNE', 'gentrix-rune')],
        'gpui': [os.environ.get('TRIAL_GPUI', 'gentrix-gpui')],
    }
    env = dict(os.environ, TRIAL_URL=f'http://127.0.0.1:{server.server_port}', GSK_RENDERER='cairo')
    for key in ('DISPLAY', 'WAYLAND_DISPLAY', 'WAYLAND_SOCKET', 'TRIAL_STREAM', 'TRIAL_RATE60',
                'TRIAL_TEXTURE', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME', 'XDG_STATE_HOME'):
        env.pop(key, None)
    if args.wayland:
        env.update(WAYLAND_DISPLAY=args.wayland, XDG_SESSION_TYPE='wayland', GDK_BACKEND='wayland', QT_QPA_PLATFORM='wayland')
    else:
        env.update(DISPLAY=args.screen, XDG_SESSION_TYPE='x11', GDK_BACKEND='x11', QT_QPA_PLATFORM='xcb')
    env['LIBGL_ALWAYS_SOFTWARE'] = '0' if args.hardware else '1'
    if name in ('gpui', 'gpui-texture'):
        env['GENTRIX_SCENE'] = 'classic'
        command = commands['gpui']
    else:
        env.update(RUNE_CPU_FIRST='off' if args.hardware else 'only', RUNE_GPU_LOG='1',
                   RUNE_UNIX_BACKEND=env['XDG_SESSION_TYPE'])
        command = commands.get(name, commands['rune'])
    if name in ('stream', 'fast', 'texture', 'gpui', 'gpui-texture'):
        env['TRIAL_STREAM'] = '1'
    if name in ('fast', 'texture', 'poll60', 'gpui', 'gpui-texture'):
        env['TRIAL_RATE60'] = '1'
    if name in ('texture', 'gpui-texture'):
        env['TRIAL_TEXTURE'] = '1'
    server.events = queue.Queue()
    path = out / 'client.log'
    with tempfile.TemporaryDirectory() as tmp, path.open('w') as log:
        env.update(HOME=tmp, TRIAL_DIR=tmp)
        until(lambda: not screen.terminal(), 'previous client still visible')
        app = launch(command, env, log)

        def issue(msg):
            send(app, msg)
            reply(app, msg.split()[0])

        def event(kind):
            while True:
                ev, signed = server.events.get(timeout=4)
                if ev['event'] != 'resize':
                    assert ev['event'] == kind and ev['state'] == [ev['role']]*2, ev
                    return ev, signed

        try:
            issue('grid Gentrix   /   Live divider     1100 x 480   |  Work and Review  /  Synthetic local profiles')
            until(screen.terminal, 'missing shell region')
            if name in ('gpui', 'gpui-texture') and not args.wayland:
                position_gpui(screen.conn)
            issue('open')
            until(lambda: boundary(screen) == 550, 'no complete initial pair')
            outer_covered = screen.colors(5, {0:MINT, 1099:BLUE})
            ready = [event('ready')[0] for _ in range(2)]
            ids = {e['role']: e['id'] for e in ready}
            assert set(ids) == {'work', 'review'}
            screen.click(150, 195)
            work, _ = event('click')
            assert work['role'] == 'work' and work['draft']
            # Same three discrete releases for each client; do not include startup.
            steps = []
            for width in [650, 430, 550]:
                t = monotonic()
                issue(f'split {width}')
                until(lambda: boundary(screen) == width, 'discrete split did not paint')
                steps.append(elapsed(t))
            before, denied_before = gpu_ticks(app.pid)
            sweeps = []
            for start, finish in [(550, 730), (730, 370), (370, 610)]:
                t = monotonic()
                samples, issued = [], []
                for n in range(1, 25):
                    goal = round(start + (finish-start)*n/24)
                    deadline = t + n/60
                    issued.append(elapsed(t))
                    issue(f'split {goal}')
                    while True:
                        samples.append([elapsed(t), boundary(screen)])
                        if monotonic() >= deadline:
                            break
                        sleep(min(.003, max(0, deadline-monotonic())))
                end = monotonic()
                until(lambda: boundary(screen) == finish, 'drag did not settle')
                sweeps.append(dict(start=start, end=finish, issued=issued, samples=samples,
                                   settle_ms=elapsed(end), duration_ms=round((end-t)*1000, 1)))
            after, denied_after = gpu_ticks(app.pid)
            gpu_ms = sum(after[k] - before[k] for k in before.keys() & after.keys()) / 1e6
            screen.grab().save(out / 'resize.png')
            for role, x in [('work', 400), ('review', 740)]:
                screen.click(x, 195)
                ev, _ = event('click')
                assert ev['id'] == ids[role] and ev['width'] == (610 if role=='work' else 490), ev
                if role == 'work':
                    assert ev['draft'] == work['draft']
            diagnostics = path.read_text()
            result = dict(client=name, steps_ms=steps, sweeps=sweeps, final_clicks=True, outer_covered=outer_covered,
                          drm_gfx_ms=round(gpu_ms, 3), drm_clients=len(before.keys() & after.keys()),
                          unreadable=denied_before + denied_after,
                          renderer=[line for line in diagnostics.splitlines()
                                    if line.startswith(('rune: a surface draws', 'Texture reader:', 'PAINT '))])
            if args.hardware and name in ('fast', 'stream', 'rune', 'poll60', 'texture'):
                assert 'a surface draws' in diagnostics and 'DiscreteGpu' in diagnostics, diagnostics
            if args.hardware and name in ('gpui', 'gpui-texture'):
                assert gpu_ms > 0, 'no readable DRM graphics activity'
            if name in ('texture', 'gpui-texture'):
                assert all(f'PAINT {role} dma-buf' in diagnostics for role in ids), diagnostics
            if args.capabilities:
                screen.click(230, 466)
                login, signed = event('signed-in')
                assert login['role'] == 'work' and signed
                screen.click(75, 466)
                saved = Path(tmp)/'release.txt'
                until(lambda: saved.exists() and saved.read_bytes() == PAYLOAD, 'wrong download')
                issue('inspect')
                until(lambda: 'Browser trial:/work' in path.read_text(), 'DevTools returned wrong document')
                issue('act')
                action, _ = event('action')
                assert action['id'] == ids['work'] and action['actions'] == 1
                screen.click(125, 360)
                key = screen.conn.keysym_to_keycode(XK.string_to_keysym('q'))
                for kind in (X.KeyPress, X.KeyRelease):
                    xtest.fake_input(screen.conn, kind, key)
                    screen.conn.sync()
                echo, _ = event('input')
                assert echo['id'] == ids['work'] and echo['draft'].replace('q','') == work['draft']
                sleep(.15)  # The input event precedes CEF paint. This capture is outside timing.
                screen.grab().save(out/'account.png')
                issue('lose-renderer')
                until(lambda: 'RENDERER_EXIT work' in path.read_text(), 'renderer termination missing')
                screen.click(790, 195)
                intact, signed = event('click')
                assert intact['id'] == ids['review'] and intact['actions'] == 0 and not signed
                until(lambda: not screen.colors(5, {100:MINT}) and screen.colors(5, {900:BLUE}),
                      'stale renderer pixels or lost sibling')
                screen.grab().save(out/'renderer.png')
                result['capabilities'] = dict(login=True, download_bytes=len(PAYLOAD), devtools=True,
                    same_page=True, keyboard=True, renderer_exit=True, isolated_sibling=True,
                    old_work_header_visible=screen.colors(5, {100:MINT}))
            return result
        except Exception:
            screen.grab().save(out/'failure.png')
            raise
        finally:
            stop(app)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--screen', required=True)
    p.add_argument('--wayland')
    p.add_argument('--out', required=True, type=Path)
    p.add_argument('--hardware', action='store_true', help='request GPU rendering; verify actual device from logs')
    p.add_argument('--capabilities', action='store_true', help='extra browser gates on CEF clients')
    p.add_argument('--rounds', type=int, default=1)
    capable = {'rune', 'fast', 'texture', 'gpui', 'gpui-texture'}
    p.add_argument('clients', nargs='+', choices=sorted(capable | {'poll60','stream','electron','gtk','qt'}))
    args = p.parse_args()
    if not __debug__ or args.rounds < 1 or (args.capabilities and set(args.clients) - capable):
        p.error('require assertions, positive rounds and supported CEF clients for --capabilities')
    screen = Screen(args.screen)
    with ThreadingHTTPServer(('127.0.0.1',0), Site) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        for i in range(args.rounds):
            off = i % len(args.clients)
            for name in args.clients[off:] + args.clients[:off]:
                out = args.out / f'{i+1}-{name}'
                out.mkdir(parents=True, exist_ok=True)
                data = exercise(screen, server, args, name, out)
                (out/'trace.json').write_text(json.dumps(data)+'\n')
                print(out.name, data['steps_ms'], [s['settle_ms'] for s in data['sweeps']], flush=True)
        server.shutdown()


if __name__ == '__main__':
    main()
