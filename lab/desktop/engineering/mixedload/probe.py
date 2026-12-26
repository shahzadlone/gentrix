"""Fault two independent boundaries in sequence, without restarting either owner."""

import json
import os
import re
import signal
import subprocess as sp
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path
from time import monotonic

from PIL import ImageChops
from Xlib.error import BadWindow

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'workspace'))
from launch import HOSTS, Scene, Session, command, process
from probe import Run, Surface, live, ms, wait_for

ORDER = 'egui iced slint gpui dioxus freya floem vizia rune qt quick gtk swing tk imgui electron'.split()
GUEST = ((270, 216, 788, 630), (808, 216, 1326, 630))
PROMPT = (275, 166, 780, 202)
JOB = re.compile(r'^job (\d{8}) row (\d{9})  abcdefghijklmnopqrstuvwxyz$', re.M)


def guest_command(kind):
    # Same guest process and isolated loopback as guests/live.py, two independent
    # profiles here, under an additional private Xvfb/PID namespace on :843.
    home = Path.home() / kind
    home.mkdir(mode=0o700)
    socket = '/tmp/.X11-unix/X843'
    args = ['bwrap', '--die-with-parent', '--unshare-net', '--unshare-pid',
            '--ro-bind', '/', '/', '--dev-bind', '/dev', '/dev', '--proc', '/proc',
            '--tmpfs', '/tmp', '--ro-bind', socket, socket, '--bind', home, home,
            '--chdir', home, '--clearenv', '--setenv', 'HOME', home]
    for key in ('PATH', 'DISPLAY', 'XAUTHORITY', 'LANG', 'LD_LIBRARY_PATH', 'GENTRIX_CHAT',
                'GENTRIX_SDK', 'GUEST_RUNTIME', 'LIBGL_ALWAYS_SOFTWARE', 'VK_DRIVER_FILES',
                'LP_NUM_THREADS'):
        if key in os.environ:
            args.extend(['--setenv', key, os.environ[key]])
    return [*args, os.environ['TRIAL_ELECTRON'], '--ozone-platform=x11', live.HERE / 'guest.cjs']


class Pairs:
    """Keep both pairs resident instead of destroying the hidden pair on tab switch."""

    def __init__(self, stack, log):
        self.pairs = {key: live.Live(stack.enter_context(process(guest_command(key), log)))
                      for key in ('gents', 'blue')}
        self.review, self.browser = self.pairs.values()

    def show(self, names, split):
        self.current = self.pairs[names[0]]
        if self.current.state[0]:
            return self.current.resize(split)  # re-inspect both DOMs and refresh both textures
        return self.current.show(names, split)

    def key(self, side, key):
        return self.current.key(side, key)

    @property
    def pixels(self):
        return self.current.pixels


class MixedScene(Scene):
    def guests(self):
        super().guests()
        # Use the free space below the real guest panes to keep both live PTY
        # samples visible. Do not derive progress from a timer in the presenter.
        for i, title in enumerate(('Unsubmitted shell line', 'Foreground output')):
            x = 285 + i * 538
            self.line(x, 752, x + 480, 752)
            self.t(x, 772, title, self.muted, 12)
            lines = self.m.lines[i].rstrip().splitlines()
            for j, line in enumerate(lines[-2:]):
                self.mono(x, 799 + 20 * j, line[:60], self.ink, 12)


def count_change(before, after):
    diff = ImageChops.difference(before, after).convert('L')
    return sum(diff.histogram()[32:])


class Stage(Run):
    def __init__(self, screen, model, proc, record):
        super().__init__(screen, model, None, {'frames': [], 'events': [], 'phase': 'mix'}, proc)
        self.scene = MixedScene(model)
        self.scene.measure = True
        self.record = record

    def frame(self):
        self.m.refresh()
        self.render()
        # The witness only orders readback. Verify every RGB channel across both
        # complete panes and PTY strips; a whole-frame average could hide a glyph.
        actual = self.s.grab(264, 110, 1066, 745)
        ref = self.pic.crop((264, 110, 1330, 855))
        diff = ImageChops.difference(actual, ref)
        err = max(hi for _, hi in diff.getextrema())
        self.record['max_error'] = max(err, self.record['max_error'])
        assert err <= 4, ('pane channel error', err)
        self.record['frames'] += 1
        self.actual = actual

    def crop(self, region):
        x, y, r, b = region
        return self.actual.crop((x - 264, y - 110, r - 264, b - 110))

    def open(self):
        self.frame()
        self.host.focus()
        self.frame()  # a fresh frame after selecting the window, not a timed sleep

    def edit(self, key, reply=None):
        side = self.m.side
        before = self.crop(GUEST[side])
        self.key(key, reply or 'text ' + key)
        self.frame()
        change = count_change(before, self.crop(GUEST[side]))
        self.record['edit_px'].append(change)
        assert change > 8, ('no visible edit', key)


@contextmanager
def presenter(name, release, screen, model, log, row, victim=False):
    args = command(name, release)
    if name == 'floem':
        args = ['env', 'FLOEM_FORCE_TINY_SKIA=1', *args]
    if not victim:
        with process(args, log) as proc:
            yield Stage(screen, model, proc, row)
        return
    # Allow a deliberate SIGKILL, not a graceful pipe close. Kill only this
    # presenter's private process group, never the controller or another host.
    with sp.Popen(args, cwd=Path.home(), stdin=sp.PIPE, stdout=sp.PIPE,
                  stderr=log, start_new_session=True) as proc:
        try:
            yield Stage(screen, model, proc, row)
        finally:
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=6)


def counter(grid, pid=None):
    lines = JOB.findall(grid)
    assert len(lines) >= 20, ('short output', len(lines))
    first = int(lines[0][1])
    pid = pid or lines[0][0]
    assert all(p == pid and int(n) == first + i for i, (p, n) in enumerate(lines))
    return pid, int(lines[-1][1])


def no_window(window):
    try:
        window.get_attributes()
    except BadWindow:
        return True
    return False


def deny_submit(owner):
    result = sp.run([*owner.prefix, 'send', '0', owner.epoch], input=b'\r', capture_output=True,
                    timeout=5, env={'PATH': os.defpath})
    assert result.returncode and b'parked' in result.stderr


def exercise(folder, release, keeper, screen, log, pairs, pool, row):
    folder.mkdir(mode=0o700)
    (folder / 'produce.py').symlink_to(HERE / 'producer.py')
    receipt = folder / 'receipt'
    review, browser = pairs.review, pairs.browser
    review.reset()
    browser.reset()
    with ExitStack() as stack:
        m = Session(folder, keeper, folder, pairs)
        owner = m.shells
        stack.callback(owner.request, 'stop')
        stack.callback(m.close)
        owner.request('send', 1, data=b'python3 -I -B produce.py\r')
        # The producer writes 64 lines per burst to a 29-row grid. Waiting for
        # a particular row can miss it entirely between two capture requests.
        def full_grid():
            grid = owner.request('capture', 1)
            if len(JOB.findall(grid)) >= 20:
                return counter(grid)

        pid, start = wait_for(full_grid, 'first contiguous foreground rows', 5)
        job_start = monotonic()

        def tick():
            return counter(owner.request('capture', 1), pid)[1]

        def prompt(text):
            expected = 'lab $ printf left' + text + 'end >> receipt'
            assert owner.wait_for(0, expected).strip() == expected and not receipt.exists()

        owner.request('send', 0, data=b'printf leftend >> receipt' + b'\x1b[D' * len('end >> receipt'))
        prompt('')
        row['phase'] = 'open'
        with presenter(row['from'], release, screen, m, log, row, victim=True) as s:
            s.open()
            s.key('h', 'text h')
            prompt('h')
            s.frame()
            draft = s.crop(PROMPT)
            row['phase'] = 'four guests'
            s.click(502, 78)
            s.frame()
            s.edit('r')
            s.click(1090, 137)
            s.edit('Return', 'enter')
            gents, pi = review.state
            assert gents['draft'] == 'r' and pi['route'] == '/settings?tab=1&modal=pi.chrome.me'
            sheet = s.crop(GUEST[1])
            s.click(675, 78)
            s.click(435, 142)
            s.frame()
            s.edit('b')
            s.click(943, 142)
            s.edit('g')
            assert [p['draft'] for p in browser.state] == ['b', 'g']
            bracket = 'controls_ms' in row

            def control(expected):
                began = monotonic()
                s.edit('n')
                row['controls_ms'].append(ms(began))
                assert [p['draft'] for p in browser.state] == ['b', expected]

            if bracket:
                control('gn')
            blue = s.crop(GUEST[0])
            job = s.crop((815, 785, 1318, 840))
            row['phase'] = 'renderer loss'
            before = tick()

            def crash():
                began = monotonic()
                review.crash(0)  # revoke, force renderer loss, await gone, attach anew
                return began, monotonic(), tick()

            fault = pool.submit(crash)
            try:
                began_edit = monotonic()
                s.edit('n')
                visible = monotonic()
                row['other_edit_ms'] = round((visible - began_edit) * 1000, 2)
                assert count_change(blue, s.crop(GUEST[0])) == 0
                assert count_change(job, s.crop((815, 785, 1318, 840))) > 8
                assert [p['draft'] for p in browser.state] == ['b', 'gnn' if bracket else 'gn']
            finally:
                began, ended, after = fault.result()
            row.update(renderer_ms=round((ended - began) * 1000, 2),
                       edit_overlap_ms=round(max(0, min(visible, ended) - max(began_edit, began)) * 1000, 2),
                       edit_before_reply=began <= visible < ended, renderer_rows=after - before)
            assert after > before and review.state[1] == pi
            if bracket:
                control('gnnn')
            restored = review.state[0]
            assert restored['pid'] != gents['pid'] and restored['lease'] != gents['lease']
            assert (restored['draft'], restored['revision']) == ('r', gents['revision'])
            review.key(0, 'x', gents['lease'])
            assert review.info['denied'] == 'stale' and review.state[0] == restored
            row['phase'] = 'fresh survivor'
            s.click(501, 78)
            s.frame()
            row['renderer_to_review_ms'] = ms(began)
            assert review.state[1] == pi
            row['pi_delta_px'] = count_change(sheet, s.crop(GUEST[1]))
            s.edit('BackSpace', 'backspace')
            assert review.state[1]['route'] == '/settings'
            s.click(439, 138)
            s.edit('k')
            assert review.state[0]['draft'] == 'rk' and review.state[0]['revision'] > restored['revision']
            s.click(673, 78)
            s.frame()
            before_browser = browser.state.copy()
            profiles = [s.crop(box) for box in GUEST]
            prompt('h')
            before = tick()
            row['phase'] = 'presenter loss'
            window = s.host.window
            killed = monotonic()
            s.proc.kill()
            assert s.proc.wait(timeout=6) == -signal.SIGKILL
        wait_for(lambda: no_window(window), 'dead presenter removed', 5)
        row['phase'] = 'authority gap'
        # The presenter is gone; the still-live controller must explicitly
        # revoke its grants. A killed UI is not itself a revocation protocol.
        m.tool('Terminal')
        assert m.park(True) == 'park'
        deny_submit(owner)
        parked = tick()
        old = review.state[0]
        review.revoke(0)
        review.key(0, 'x', old['lease'])
        assert review.info['denied'] == 'revoked'
        review.grant(0)
        review.key(0, 'x', old['lease'])
        assert review.info['denied'] == 'stale'
        assert review.state[0]['draft'] == 'rk' and review.state[0]['revision'] == old['revision']
        prompt('h')
        row['phase'] = 'replacement'
        with presenter(row['to'], release, screen, m, log, row) as s:
            s.open()
            row['parked_ms'] = ms(killed)
            s.key('x', 'text x')
            prompt('h')
            row['parked_rows'] = tick() - parked
            assert row['parked_rows'] > 0
            assert s.key('F9', 'f9') == 'recover'
            s.frame()
            row['resume_ms'] = ms(killed)
            row['presenter_rows'] = tick() - before
            row['prompt_delta_px'] = count_change(draft, s.crop(PROMPT))
            assert row['prompt_delta_px'] == 0
            prompt('h')
            s.key('i', 'text i')
            prompt('hi')
            s.frame()
            assert count_change(draft, s.crop(PROMPT)) > 8
            row['phase'] = 'restored profiles'
            s.click(677, 78)
            s.frame()
            assert browser.state == before_browser
            row['profiles_ms'] = ms(killed)
            row['profiles_delta_px'] = [count_change(old, s.crop(box)) for old, box in zip(profiles, GUEST)]
            s.edit('Return', 'enter')
            assert browser.state[0]['path'] == '/preview' and browser.state[0]['draft'] == 'b'
            assert browser.state[1] == before_browser[1]
            s.click(504, 78)
            s.frame()
            s.edit('s')
            assert review.state[0]['draft'] == 'rks' and review.state[1]['route'] == '/settings'
            row['phase'] = 'submit'
            s.click(338, 78)
            s.frame()
            prompt('hi')
            s.key('Return', 'enter')
            owner.wait_for(0, '>> receipt\nlab $')
            s.frame()
            assert receipt.read_bytes() == b'lefthiend'
            row['rows'] = tick() - start
            row['job_ms'] = ms(job_start)
        row['phase'] = 'teardown'
    wait_for(lambda: not (folder / 'owner/control').exists() and not Path(f'/proc/{int(pid)}').exists(),
             'keeper and foreground job shutdown', 5)
    row['phase'] = 'complete'


def main(out, release, keeper, args):
    if not __debug__ or not (os.environ['DISPLAY'] == os.environ['GENTRIX_PRIVATE_DISPLAY'] == ':843'
                            and Path(os.environ['XAUTHORITY']) == out / 'auth'
                            and Path.home() == out / 'home' and os.environ['GENTRIX_BACKEND'] == 'xvfb'):
        raise RuntimeError('use run.sh on the private seat')
    bracket = args[:1] == ['--bracket']
    names = (args[1:] if bracket else args) or ORDER
    assert set(ORDER) == set(HOSTS) and len(names) == len(set(names)) and set(names) <= set(HOSTS)
    results = {'runs': [], 'failures': []}
    with ExitStack() as stack:
        screen = Surface()
        stack.callback(screen.conn.close)
        log = stack.enter_context((out / 'private.log').open('w'))
        pairs = Pairs(stack, log)
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
        for name, target in zip(names, names[1:] + names[:1]):
            row = {'from': name, 'to': target, 'phase': 'prepare', 'frames': 0, 'max_error': 0, 'edit_px': []}
            if bracket:
                row['controls_ms'] = []
            try:
                exercise(out / name, release, keeper, screen, log, pairs, pool, row)
            except (AssertionError, ValueError, OSError, RuntimeError, sp.SubprocessError) as exc:
                traceback.print_exc(file=log)
                log.flush()
                row['error'] = type(exc).__name__
                results['failures'].append(row)
            else:
                results['runs'].append(row)
            print(name, target, row['phase'], row.get('renderer_ms'), row.get('resume_ms'), flush=True)
            (out.parent / 'results.json').write_text(json.dumps(results, indent=2) + '\n')


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:4]), sys.argv[4:])
