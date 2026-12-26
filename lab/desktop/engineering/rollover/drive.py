"""Exercise the same two live PTYs across four installed, interactive desktops."""

import argparse
from contextlib import contextmanager, ExitStack
import gzip
import json
import os
from pathlib import Path
import re
from select import select
import shutil
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
from time import monotonic
import traceback

from PIL import Image, ImageChops, ImageDraw

from archive import record
from release import CAPTIONS, HERE, Releases, ms
from acceptance import HOSTS, Host, Surface, Shells, button, click, layout, type_in, wait_for
from scene import font


def label(text, *, footer=False):
    """Independent reference strip: no screenshot or controller output as input."""
    if footer:
        strip = Image.new('RGB', (232, 22), '#0b0b0b')
        ImageDraw.Draw(strip).text((227, 11), text, fill='#a3ada9', font=font(11, 500, 'inter'), anchor='rm')
        return 1080, 872, strip
    strip = Image.new('RGB', (260, 20), '#141414')
    ImageDraw.Draw(strip).text((3, 10), text, fill='#eaf0ee', font=font(13, 450, 'commit-mono'), anchor='lm')
    return 818, 173, strip


def visible(screen, reference):
    x, y, image = reference
    actual = screen.grab(x, y, *image.size)
    delta = ImageChops.difference(actual, image)
    return max(high for _, high in delta.getextrema()) <= 3


def check_draft(host, owner, draft):
    prompt = 'lab $ echo ' + draft
    owner.wait_for(1, prompt)
    assert owner.request('capture', 1).rstrip() == prompt
    strip = label(prompt)
    wait_for(lambda: visible(host.screen, strip), 'visible draft', 4)


def gone(host):
    return host.window is None or host.window.id not in {
        w.id for w in host.screen.root.query_tree().children
    }


@contextmanager
def desktop(screen, argv, version, row, draft=None):
    footer = label(CAPTIONS[version], footer=True)
    line = label('lab $ echo ' + draft) if draft else None
    # Pre-position the pointer so the immediate close needs no motion delay.
    screen.move(1210, 78)
    start = monotonic()
    with sp.Popen(argv, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sys.stderr) as proc:
        host = Host(screen, proc)
        try:
            wait_for(host.locate, 'installed workspace window', 15)
            wait_for(lambda: visible(screen, footer) and (not line or visible(screen, line)),
                     'installed footer and draft', 5)
            painted = monotonic()
            observation = {'version': version, 'launch_ms': round((painted - start) * 1000, 1)}
            row['windows'].append(observation)
            x, y, ref = footer
            picture = screen.grab(x, y, *ref.size)
            yield host, picture
            assert host.owns_focus() and visible(screen, footer)
            if host.window.query_pointer().win_y != 78:
                screen.move(1210, 78)
            observation['paint_to_leave_ms'] = ms(painted)
            start = monotonic()
            button(screen, True)
            button(screen, False)
            assert proc.wait(timeout=10) == 0
            wait_for(lambda: gone(host), 'old window removal', 4)
            observation['leave_ms'] = ms(start)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
                wait_for(lambda: gone(host), 'failed window removal', 8)


def inventory(owner):
    header, columns, *rows = owner.request('list').splitlines()
    assert header.split() == ['owner', owner.epoch, '2']
    panes = [dict(zip(columns.split(), row.split(), strict=True)) for row in rows]
    assert [p['ID'] for p in panes] == ['0', '1']
    assert all(p['STATE'] == 'live' and p['STATUS'] == 'running' and p['DRAINED'] == '0' for p in panes)
    return panes


def foreground(pid):
    # Linux /proc stat: tty_nr, tpgid. No process names or PIDs leave this run.
    fields = (Path('/proc') / str(pid) / 'stat').read_text().rsplit(')', 1)[1].split()
    return int(fields[4]), int(fields[5])


class Continuity:
    def __init__(self, stack, owner, session, row):
        self.owner, self.session, self.row = owner, session, row
        self.initial = inventory(owner)
        self.shells = [int(p['SHELL']) for p in self.initial]
        self.tty = [foreground(pid) for pid in self.shells]
        self.worker = self.tty[0][1]
        assert self.tty[0][0] != self.tty[1][0] and self.tty[1][1] == self.shells[1]
        assert self.worker > 0 and self.worker not in self.shells
        assert os.getsid(self.worker) == self.shells[0]
        self.fds = [os.pidfd_open(pid) for pid in [*self.shells, self.worker]]
        for fd in self.fds:
            stack.callback(os.close, fd)
        self.row['checkpoints'] = []

    def progress(self):
        match = re.search(r'^Packed (\d+)$', self.owner.request('capture', 0), re.M)
        assert match is not None
        return int(match[1])

    def check(self, phase, draft, *, detached=False):
        first = self.progress()
        if detached:
            wait_for(lambda: self.progress() > first, 'work with no window', 3)
        state = layout(self.session)
        assert state['epoch'] == self.owner.epoch and state['active'] == 1 and not state['parked']
        panes = inventory(self.owner)
        assert self.shells == [int(p['SHELL']) for p in panes]
        assert not select(self.fds, [], [], 0)[0]
        assert self.tty == [foreground(pid) for pid in self.shells]
        deltas = [int(p['INPUT_GEN']) - int(before['INPUT_GEN']) for p, before in zip(panes, self.initial)]
        assert deltas[0] == 0 and deltas[1] > 0
        assert self.owner.request('capture', 1).rstrip() == 'lab $ echo ' + draft
        current = self.progress()
        self.row['checkpoints'].append({
            'phase': phase, 'records': current, 'input_generation_delta': deltas,
            'draft_chars': len(draft), 'detached_growth': current - first if detached else None,
        })

    def finish(self, host, project):
        # This should execute exactly the original edited line, only now.
        type_in(host, ['Return'])
        result = self.owner.wait_for(1, '\nabdec\n')
        assert result.rstrip().splitlines() == ['lab $ echo abdec', 'abdec', 'lab $']
        type_in(host, [*'touch seal', 'Return'])
        result = self.owner.wait_for(0, 'Sealed ')
        total = int(re.search(r'^Sealed (\d+)$', result, re.M)[1])
        assert total >= self.row['checkpoints'][-1]['records']
        assert select([self.fds[2]], [], [], 3)[0]
        with gzip.open(project / 'parcel.gz', 'rb') as stream:
            for index in range(1, total + 1):
                expected = record(index)
                assert stream.read(len(expected)) == expected
            assert not stream.read(1)
        self.row['verified_records'] = total
        self.row['archive_bytes'] = (project / 'parcel.gz').stat().st_size


def locked(argv):
    other = sp.run(argv, stdin=sp.DEVNULL, capture_output=True, timeout=6)
    assert other.returncode != 0 and b'BlockingIOError' in other.stderr


def exercise(work, screen, release, keeper, name, row):
    session = work / 'session'
    project = work / 'Parcels'
    project.mkdir()
    shutil.copyfile(HERE / 'archive.py', project / 'job')
    feed = Releases(work, name, release, row)
    shared = ['--keeper', keeper, '--session', session]
    a = feed.publish(1) + shared
    row['phase'] = 'initial desktop'
    with ExitStack() as stack:
        with desktop(screen, a + ['--project', project], 1, row) as (h, original):
            owner = Shells(session / 'owner', keeper, layout(session)['epoch'])
            row['phase'] = 'archive and draft'
            type_in(h, [*'python3 job', 'Return'])
            owner.wait_for(0, 'Packed ')
            live = Continuity(stack, owner, session, row)
            click(screen, 1100, 365)
            type_in(h, [*'echo ac', 'Left'])
            check_draft(h, owner, 'ac')
            live.check('A before upgrade', 'ac')
            row['phase'] = 'live upgrade'
            b = feed.publish(2) + shared
            locked(b)
            type_in(h, 'b')
            check_draft(h, owner, 'abc')
            live.check('A after publication of B', 'abc')
        live.check('A closed', 'abc', detached=True)
        row['phase'] = 'upgraded desktop'
        with desktop(screen, b, 2, row, 'abc') as (h, upgrade):
            delta = ImageChops.difference(original, upgrade).convert('L')
            row['changed_pixels'] = sum(delta.histogram()[4:])
            assert row['changed_pixels'] > 100
            live.check('B attached', 'abc')
            type_in(h, 'd')
            check_draft(h, owner, 'abdc')
            live.check('B before rollback', 'abdc')
            row['phase'] = 'live rollback'
            rollback = feed.publish(3) + shared
            locked(rollback)
            type_in(h, 'e')
            check_draft(h, owner, 'abdec')
            live.check('B after publication of A', 'abdec')
        live.check('B closed', 'abdec', detached=True)
        row['phase'] = 'rollback and immediate leave'
        feed.publish(2, reject=True)
        with desktop(screen, rollback, 1, row, 'abdec') as (_, restored):
            assert restored == original
        live.check('restored A closed', 'abdec', detached=True)
        row['phase'] = 'reattach and edit'
        with desktop(screen, rollback, 1, row, 'abdec') as (h, restored):
            assert restored == original
            live.check('A reattached', 'abdec')
            type_in(h, 'f')
            check_draft(h, owner, 'abdefc')
            live.check('A edited', 'abdefc')
            type_in(h, ['BackSpace'])
            check_draft(h, owner, 'abdec')
            row['phase'] = 'seal and verify'
            live.finish(h, project)
        row['phase'] = 'explicit end'
        assert not select(live.fds[:2], [], [], 0)[0]
        sp.run([*rollback, '--end-sessions'], input=b'end\n', stdout=sp.DEVNULL, timeout=8, check=True)
        for fd in live.fds[:2]:
            assert select([fd], [], [], 3)[0]
        row['phase'] = 'complete'


def main(release, keeper, output, names):
    if os.environ.get('DISPLAY') != ':871' or os.environ.get('GENTRIX_PRIVATE_DISPLAY') != ':871':
        raise SystemExit('Use run.sh on its isolated X server')
    screen = Surface()
    clients = {}
    try:
        for name in names or HOSTS:
            row = clients[name] = {'phase': 'install', 'windows': []}
            with TemporaryDirectory() as directory:
                work = Path(directory)
                try:
                    exercise(work, screen, release, keeper, name, row)
                except (AssertionError, RuntimeError, OSError, ValueError, sp.SubprocessError) as exc:
                    row['failure'] = type(exc).__name__
                    traceback.print_exc()
                    session = work / 'session'
                    if (session / 'owner/control').exists():
                        saved = layout(session)
                        Shells(session / 'owner', keeper, saved['epoch']).request('stop')
            print(name, row['phase'], row.get('failure', ''), flush=True)
            output.write_text(json.dumps({'clients': clients}, indent=2) + '\n')
    finally:
        screen.conn.close()
    if not all(row['phase'] == 'complete' for row in clients.values()):
        raise SystemExit(1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for pos in ('release', 'keeper', 'output'):
        parser.add_argument(pos, type=Path)
    parser.add_argument('names', nargs='*', choices=HOSTS)
    main(**vars(parser.parse_args()))
