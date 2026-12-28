"""Weston headless, same GL compositor on Mesa hardware and software devices."""

from hashlib import sha256
import os
from pathlib import Path
import json
import re
import subprocess as sp
from time import monotonic_ns, sleep

from PIL import Image, ImageChops
from journey import workspace, wait_for


SIZE = (1360, 880)
# Right data pane only. Exclude bottom status, terminal cursor and navigation.
REGION = (823, 175, 1325, 424)


def changed(a, b):
    red, green, blue = ImageChops.difference(a, b).split()
    any_channel = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    return a.width * a.height - any_channel.histogram()[0]


def screenshot(env):
    sp.run(['weston-screenshooter'], env=env, check=True, timeout=5, stdout=sp.DEVNULL)
    file, = Path.cwd().glob('wayland-screenshot-*.png')
    with Image.open(file) as raw:
        assert raw.size == SIZE
        frame = raw.convert('RGB')
    file.unlink()
    return frame


def gfx_time(pid):
    # Multiple dup'd render-node FDs may refer to one DRM file description.
    clients = {}
    for fd in Path(f'/proc/{pid}/fdinfo').iterdir():
        try:
            fields = dict(s.split(':', 1) for s in fd.read_text().splitlines() if ':' in s)
        except FileNotFoundError:
            continue
        if 'drm-engine-gfx' in fields:
            clients[fields['drm-client-id']] = int(fields['drm-engine-gfx'].split()[0])
    return sum(clients.values())


def ns(stamp):
    sec, frac = stamp
    return sec * 1_000_000_000 + frac


def timings(log, windows):
    # Do not include framebuffer captures or initial paints in the workload.
    points = [json.loads(line) for line in log.splitlines() if line.startswith('{ "T":')]
    durations = []
    for start, stop in windows:
        frames = []
        begin = None
        for point in points:
            time = ns(point['T'])
            if not start < time < stop:
                continue
            if point['N'] == 'core_repaint_begin':
                begin = time
            if point['N'] == 'core_repaint_posted' and begin is not None:
                frames.append(round((time - begin) / 1000, 1))
                begin = None
        assert frames, 'no compositor repaint during view change'
        durations.append(frames)
    return durations


def sample(c, pane, t, software, refs, out, save):
    env = dict(os.environ, QT_QPA_PLATFORM='wayland', WAYLAND_DISPLAY='bench', XDG_SESSION_TYPE='wayland',
               LIBGL_ALWAYS_SOFTWARE=str(int(software)), LP_NUM_THREADS='4')
    args = ['weston', '-Bheadless', '--renderer=gl', '--shell=kiosk', '--no-config', '--idle-time=0',
            '--socket=bench', '--debug', '--fake-seat', '--logger-scopes=log,timeline', '--width=1360', '--height=880']
    windows, deltas, samples = [], [], []
    with open('weston.log', 'w') as log, sp.Popen(args, env=env, stderr=log) as compositor:
        try:
            wait_for(Path('bench').is_socket, 'private Weston socket')
            with sp.Popen([t.bin / 'window', t.root / 'workspace'], env=env) as client:
                try:
                    sleep(.85)
                    assert client.poll() is None
                    for view in ['grid', 'table'] * 4:
                        before = gfx_time(compositor.pid)
                        start = monotonic_ns()
                        state = c.act('view', pane=pane, view=view)
                        assert state['panes'][2]['view'] == view and state['panes'][2]['selected'] == 1
                        sleep(.38)  # more than two 150 ms workspace polls
                        end = monotonic_ns()
                        delta = gfx_time(compositor.pid) - before
                        frame = screenshot(env)
                        capture = frame.crop(REGION)
                        if view not in refs:
                            refs[view] = capture
                        pixels = changed(capture, refs[view])
                        if save and not windows:
                            label = 'software' if software else 'hardware'
                            frame.save(out / 'images' / f'{label}-{view}.webp', lossless=True)
                        windows.append((start, end))
                        deltas.append(delta)
                        samples.append(dict(view=view, changed=pixels,
                                            hash=sha256(capture.tobytes()).hexdigest()[:16]))
                finally:
                    client.terminate()
        finally:
            compositor.terminate()
    log = Path('weston.log').read_text()
    renderer = re.search(r'GL renderer: (.*)', log)[1]
    device = re.search(r'Using rendering device: (.*)', log)
    assert ('llvmpipe' in renderer) == software
    if not software:
        assert device and '/dev/dri/renderD' in device[1]
    return dict(renderer=renderer, device=device[1] if device else None, captures=samples,
                gfx_ns=deltas[2:], post_us=timings(log, windows[2:]))


def compare(binary, out, open_source):
    refs = {}
    with workspace(binary, Path.cwd(), 5) as t:
        c, pane = open_source(t)
        c.act('select', pane=pane, row=1)
        runs = [sample(c, pane, t, software, refs, out, i < 2)
                for i, software in enumerate((False, True, True, False))]
    area = refs['grid'].width * refs['grid'].height
    pixels = changed(refs['grid'], refs['table'])
    assert pixels > .05 * area and all(s['changed'] < pixels / 10 for run in runs for s in run['captures'])
    return dict(weston=sp.check_output(['weston', '--version'], text=True).strip(), size=SIZE, region=REGION,
                runs=runs, changed=pixels, sha256={k: sha256(v.tobytes()).hexdigest() for k, v in refs.items()})
