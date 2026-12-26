"""Lose the entire checkpointing broker twice; keep the presenter and other owners alive."""

import json
import os
import signal
import subprocess as sp
import sys
import traceback
from contextlib import ExitStack
from pathlib import Path
from select import select
from time import monotonic

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from mixedload.probe import (ORDER, GUEST, PROMPT, JOB, MixedScene, Pairs, Session, Surface,
                             count_change, counter, guest_command, live, ms, presenter, process, wait_for)


class Checkpoints(live.Live):
    def show(self, names, split):
        return super().show(['gents', 'review'], split)

    def authorize(self, side, epoch):
        self._request('grant', side=side, epoch=epoch)

    def key(self, side, key, lease=None):
        return super().key(side, key, self.state[side]['lease'] if lease is None else lease)


class Brokers(Pairs):
    def __init__(self, stack, name, browser, log, record):
        self.pairs = {'blue': browser}
        self.record = record
        self.stack = stack
        self.log = log
        home = 'draft-' + name
        self.root = Path.home() / home
        self.args = guest_command(home)
        self.args[-1] = HERE / 'broker.cjs'
        self.start()

    def show(self, names, split):
        opening = self.pairs[names[0]].state[0] is None
        pixels = super().show(names, split)
        if not opening or 'fences' not in self.record:
            return pixels
        # Test an admission rule, not an image-matching retry: no access to the
        # expected draft or a pre-kill picture. Require two consecutive equal
        # paints of the newly opened pair without replaying any input.
        start = monotonic()
        first = prior = tuple(pixels)
        captures = 1
        while monotonic() - start < 3:
            pixels = self.current.resize(split)
            captures += 1
            if tuple(pixels) == prior:
                self.record['fences'].append({'ms': ms(start), 'captures': captures,
                                              'changed': tuple(pixels) != first})
                return pixels
            prior = tuple(pixels)
        raise TimeoutError('two consecutive matching guest paints')

    def start(self):
        # The last incarnation exits normally. Earlier ones lose their complete
        # bwrap process group and private guest PID namespace, not just a page.
        proc = self.stack.enter_context(sp.Popen(self.args, stdin=sp.PIPE, stdout=sp.PIPE,
                                               stderr=self.log, cwd=Path.home(), start_new_session=True))
        self.stack.callback(self.close, proc)
        self.pairs['gents'] = self.review = Checkpoints(proc)
        return self.review

    @staticmethod
    def close(proc):
        if proc.poll() is None:
            proc.stdin.close()
            try:
                assert proc.wait(timeout=8) == 0
            finally:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGKILL)

    def kill(self):
        proc = self.review.proc
        assert proc.poll() is None
        os.killpg(proc.pid, signal.SIGKILL)
        assert proc.wait(timeout=6) == -signal.SIGKILL
        assert select([proc.stdout], [], [], 5)[0] and proc.stdout.read(1) == b''

    def checkpoint(self, revision, text):
        # Independently read the file with the entire writer process gone.
        saved = json.loads((self.root / 'fixture-0.json').read_text())
        assert saved == {'id': 'fixture-0', 'revision': revision, 'text': text}
        assert not (self.root / 'fixture-1.json').exists()


class Desk(Session):
    def click(self, x, y):
        if self.view == 'Review' and 695 <= y < 737:
            for side, left in enumerate((285, 823)):
                if left <= x < left + 195:
                    self.side = side
                    app = self.guest.review
                    app.authorize(side, app.info['epoch'])
                    return
        return super().click(x, y)


class CheckpointScene(MixedScene):
    def guests(self):
        super().guests()
        if self.m.view != 'Review':
            return
        for i, pane in enumerate(self.m.guest.review.state):
            x = 270 + i * 538
            self.box(x, 119, 518, 90, self.panel)
            self.title(x + 16, 146, ('Gents  /  Saved + pending', 'Gents  /  Pending only')[i], 20)
            self.t(x + 16, 184, f"Revision {pane['revision']}   /   " +
                   ('unsaved changes' if pane['dirty'] else 'no pending changes'), self.muted)
            self.box(x, 694, 518, 48, self.panel)
            if pane['writable']:
                self.t(x + 16, 716, 'Enter saves locally   /   Sending disabled', self.accent)
            else:
                self.box(x + 15, 695, 195, 42, self.tint)
                self.t(x + 30, 716, 'Allow editing here', self.accent)


def exercise(out, release, keeper, name, screen, log, browser, row):
    folder = out / name
    folder.mkdir(mode=0o700)
    (folder / 'produce.py').symlink_to(HERE / 'producer.py')
    browser.reset()
    with ExitStack() as stack:
        apps = Brokers(stack, name, browser, log, row)
        m = Desk(folder, keeper, folder, apps)
        owner = m.shells
        stack.callback(owner.request, 'stop')
        stack.callback(m.close)
        owner.request('send', 1, data=b'python3 -I -B produce.py\r')

        def sample():
            grid = owner.request('capture', 1)
            if len(JOB.findall(grid)) >= 20:
                return counter(grid)

        pid, initial = wait_for(sample, 'foreground output', 5)

        def tick():
            return counter(owner.request('capture', 1), pid)[1]

        owner.request('send', 0, data=b'echo leftend' + b'\x1b[D' * 3)
        owner.wait_for(0, 'lab $ echo leftend')
        row['phase'] = 'open'
        s = stack.enter_context(presenter(name, release, screen, m, log, row))
        s.scene = CheckpointScene(m)
        s.scene.measure = True
        s.open()
        s.key('h', 'text h')
        owner.wait_for(0, 'lab $ echo lefthend')
        s.frame()
        prompt = s.crop(PROMPT)
        row['phase'] = 'committed and pending'
        s.click(502, 78)
        s.frame()
        guest = apps.review
        empty = s.crop(GUEST[1])
        assert not any(p['writable'] or p['draft'] for p in guest.state)
        s.click(375, 716)
        letter = chr(97 + ORDER.index(name))
        s.edit(letter)
        s.key('Return', 'enter')
        assert guest.state[0]['revision'] == 1 and not guest.state[0]['dirty']
        s.frame()
        saved = s.crop(GUEST[0])
        s.edit('x')
        s.click(915, 716)
        s.edit('y')
        assert [p['draft'] for p in guest.state] == [letter + 'x', 'y']
        assert all(p['dirty'] and p['writable'] for p in guest.state)
        pending = [s.crop(box) for box in GUEST]
        old_epoch = guest.info['epoch']
        old_lease = guest.state[0]['lease']
        s.click(675, 78)
        s.frame()
        s.edit('g')
        s.click(435, 143)
        s.edit('b')
        other = s.crop(GUEST[1])
        gold = browser.state[1]
        blue = browser.state[0]
        row['phase'] = 'whole broker loss'
        before = tick()
        fault = monotonic()
        apps.kill()
        row['dead_ms'] = ms(fault)
        dead = tick()
        apps.checkpoint(1, letter)
        began = monotonic()
        s.edit('n')
        row['other_edit_ms'] = ms(began)
        browser.resize(560)
        s.frame()
        assert browser.state[1] == gold and browser.state[0]['draft'] == 'bn'
        assert all(browser.state[0][key] == blue[key] for key in ('pid', 'lease'))
        row['other_delta_px'] = count_change(other, s.crop(GUEST[1]))
        row['offline_rows'] = tick() - dead
        assert row['offline_rows'] > 0
        assert owner.request('capture', 0).strip() == 'lab $ echo lefthend'
        row['phase'] = 'cold broker'
        began = monotonic()
        guest = apps.start()
        s.click(502, 78)
        s.frame()
        row['reopen_ms'] = ms(began)
        row['gap_ms'] = ms(fault)
        row['fault_rows'] = tick() - before
        assert guest.info['epoch'] != old_epoch
        assert [(p['draft'], p['revision']) for p in guest.state] == [(letter, 1), ('', 0)]
        assert not any(p['writable'] or p['dirty'] for p in guest.state)
        row['saved_delta_px'] = count_change(saved, s.crop(GUEST[0]))
        row['empty_delta_px'] = count_change(empty, s.crop(GUEST[1]))
        row['lost_px'] = [count_change(p, s.crop(box)) for p, box in zip(pending, GUEST)]
        assert min(row['lost_px']) > 8
        row['phase'] = 'fresh authority'
        restored = guest.state.copy()
        guest.authorize(0, old_epoch)
        assert guest.info['denied'] == 'generation' and guest.state == restored
        s.key('z', 'text z')
        assert guest.info['denied'] == 'ungranted' and guest.state == restored
        s.click(375, 716)
        fresh = guest.state.copy()
        assert fresh[0]['writable'] and fresh[0]['lease'] != old_lease and not fresh[1]['writable']
        guest.key(0, 'x', old_lease)
        assert guest.info['denied'] == 'stale' and guest.state == fresh
        s.click(935, 142)
        s.key('z', 'text z')
        assert guest.info['denied'] == 'ungranted' and guest.state == fresh
        s.click(435, 142)
        s.edit('k')
        row['writable_ms'] = ms(fault)
        s.key('Return', 'enter')
        assert guest.state[0]['revision'] == 2 and not guest.state[0]['dirty']
        generation = guest.info['epoch']
        s.frame()
        revision_two = s.crop(GUEST[0])
        row['phase'] = 'second loss'
        s.click(675, 78)
        s.frame()
        assert browser.state[1] == gold and browser.state[0]['draft'] == 'bn'
        # Kill the new process with an acknowledged second revision. This is
        # an independent read after death, not checking the in-memory reply.
        start = monotonic()
        apps.kill()
        apps.checkpoint(2, letter + 'k')
        guest = apps.start()
        s.click(502, 78)
        s.frame()
        row['second_gap_ms'] = ms(start)
        assert guest.info['epoch'] != generation
        assert [(p['draft'], p['revision']) for p in guest.state] == [(letter + 'k', 2), ('', 0)]
        assert not any(p['writable'] or p['dirty'] for p in guest.state)
        row['revision_two_delta_px'] = count_change(revision_two, s.crop(GUEST[0]))
        row['phase'] = 'surviving owners'
        s.click(675, 78)
        s.frame()
        assert browser.state[1] == gold and browser.state[0]['draft'] == 'bn'
        s.click(338, 78)
        s.frame()
        row['prompt_delta_px'] = count_change(prompt, s.crop(PROMPT))
        assert row['prompt_delta_px'] == 0
        s.key('i', 'text i')
        owner.wait_for(0, 'lab $ echo lefthiend')
        s.key('Return', 'enter')
        owner.wait_for(0, '\nlefthiend\nlab $')
        s.frame()
        row['rows'] = tick() - initial
        row['phase'] = 'teardown'
    wait_for(lambda: not (folder / 'owner/control').exists() and not Path(f'/proc/{int(pid)}').exists(),
             'keeper and producer shutdown', 5)
    row['phase'] = 'complete'


def main(out, release, keeper, args):
    if not __debug__ or not (os.environ['DISPLAY'] == os.environ['GENTRIX_PRIVATE_DISPLAY'] == ':843'
                            and Path(os.environ['XAUTHORITY']) == out / 'auth'
                            and Path.home() == out / 'home' and os.environ['GENTRIX_BACKEND'] == 'xvfb'):
        raise RuntimeError('use run.sh --broker on the private seat')
    fenced = args[:1] == ['--fenced']
    names = (args[1:] if fenced else args) or ORDER
    assert set(names) <= set(ORDER) and len(set(names)) == len(names)
    results = {'runs': [], 'failures': []}
    with ExitStack() as stack:
        screen = Surface()
        stack.callback(screen.conn.close)
        log = stack.enter_context((out / 'private.log').open('w'))
        browser = live.Live(stack.enter_context(process(guest_command('blue'), log)))
        for name in names:
            row = {'client': name, 'phase': 'prepare', 'frames': 0, 'max_error': 0, 'edit_px': []}
            if fenced:
                row['fences'] = []
            try:
                exercise(out, release, keeper, name, screen, log, browser, row)
            except (AssertionError, ValueError, OSError, RuntimeError, sp.SubprocessError) as exc:
                traceback.print_exc(file=log)
                log.flush()
                row['error'] = type(exc).__name__
                results['failures'].append(row)
            else:
                results['runs'].append(row)
            print(name, row['phase'], row.get('gap_ms'), row.get('lost_px'), flush=True)
            (out.parent / 'broker.json').write_text(json.dumps(results, indent=2) + '\n')


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:4]), sys.argv[4:])
