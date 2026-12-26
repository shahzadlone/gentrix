"""Private-seat return probes; keep all shell IDs, terminal output and logs private."""

import json
import os
from pathlib import Path
import re
from select import select
import subprocess as sp
import sys
from time import monotonic, sleep
import traceback

from Xlib import X, XK
from Xlib.ext import xtest
from Xlib.error import BadDrawable, BadWindow

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'workspace'))
from launch import command as command, HOSTS as HOSTS, Session, process as process
from probe import Host as Host, Run, Surface as Surface, ms, wait_for as wait_for
from endurance.probe import hidden as hidden, fields as fields

ERRORS = (AssertionError, OSError, RuntimeError, ValueError, sp.SubprocessError,
          BadWindow, BadDrawable)


def arguments():
    root, release, keeper = map(Path, sys.argv[1:])
    if (not __debug__ or os.environ.get('DISPLAY') != ':842' or
            os.environ.get('GENTRIX_PRIVATE_DISPLAY') != ':842' or
            Path(os.environ['XAUTHORITY']) != root / 'auth' or
            Path.home() != root / 'home' or root.stat().st_mode & 0o077):
        raise RuntimeError('Use run.sh with a new private folder')
    return root, release, keeper


def record(out, row):
    print(json.dumps(row, separators=(',', ':'), allow_nan=False), file=out, flush=True)


def failure(row, exc, log):
    row['error'] = type(exc).__name__
    traceback.print_exc(file=log)
    log.flush()
    print(row['host'], row['step'], row['error'], flush=True)


def view(screen, session, proc):
    row = dict(phase='sample', frames=[], events=[], checks=[])
    return Run(screen, session, None, row, proc)


def paint(stage, row):
    stage.render(check=True)
    row['max_mae'] = max(row.get('max_mae', 0), stage.row['checks'][-1][1])
    row['frames'] = row.get('frames', 0) + 1


def inject(stage, key, hold=0):
    assert stage.host.owns_focus(), 'wrong focus'
    conn = stage.s.conn
    code = conn.keysym_to_keycode(XK.string_to_keysym(key))
    assert code
    xtest.fake_input(conn, X.KeyPress, code)
    if hold:
        conn.flush()
        sleep(hold / 1000)
    xtest.fake_input(conn, X.KeyRelease, code)
    conn.sync()


def receipt(stage, row, key, want, hold=0):
    """One XTEST press. Capture duplicates without feeding a suspect stream to either PTY."""
    row['step'] = key
    fd = stage.proc.stdout.fileno()
    if select([fd], [], [], 0)[0]:
        row['unexpected'] = 'prior bytes or EOF'
        raise RuntimeError('unclean input boundary')
    t = monotonic()
    inject(stage, key, hold)
    if not select([fd], [], [], 2)[0]:
        row['unexpected'] = 'no receipt in 2 s'
        raise TimeoutError(key)
    first = os.read(fd, 4096)
    row.setdefault('receipts_ms', {})[key] = ms(t)
    if not first:
        row['unexpected'] = 'EOF'
        raise RuntimeError('closed input')
    # Observe every park/return for 50 ms after its first response. Other keys
    # have a pre-send boundary and an exact PTY witness rather than a delay.
    if key in ('F8', 'F9', 'Return'):
        deadline = monotonic() + .05
        while select([fd], [], [], max(0, deadline - monotonic()))[0]:
            more = os.read(fd, 4096)
            if not more or len(first) > 4096:
                row['unexpected'] = 'closed or overflowing stream'
                raise RuntimeError('stream')
            first += more
    lines = first.decode().splitlines()
    if not first.endswith(b'\n') or lines != [want]:
        row['unexpected'] = ('duplicate' if len(lines) > 1 and all(v == want for v in lines)
                             else 'different or incomplete')
        row['responses'] = len(lines)
        raise ValueError('not one receipt')
    return stage.m.input(lines[0])


class Pair:
    """One unchanged draft; one live Bash job advanced outside the input channel."""
    def __init__(self, stack, root, keeper):
        root.mkdir(mode=0o700)
        os.mkfifo(root / '.tick', 0o600)
        self.gate = os.open(root / '.tick', os.O_RDWR)
        stack.callback(os.close, self.gate)
        # Keep the job alive in this shell. Every FIFO line produces one result
        # and one append, with no further PTY sends and no timer assumptions.
        (root / '.job').write_text(
            'n=0; echo tick-$$-0\n'
            'while read -r; do ((++n)); echo "$n" >>.count; echo tick-$$-$n; done <.tick\n')
        self.model = Session(root, keeper, root)
        self.shells = self.model.shells
        stack.callback(self.shells.request, 'stop')
        stack.callback(self.model.close)
        self.shells.request('send', 1, data=b'. .job\r')
        first = self.shells.wait_for(1, '-0\n')
        self.job = re.search(r'\ntick-(\d+)-0\n', first)[1]
        self.n = 0
        self.shells.request('send', 0, data=b'echo shell-$$\recho draft')
        self.draft = self.shells.wait_for(0, 'echo draft\n')
        assert re.search(r'\nshell-\d+\n', self.draft)
        self.model.refresh()

    def advance(self):
        self.n += 1
        assert os.write(self.gate, b'go\n') == 3
        witness = f'\ntick-{self.job}-{self.n}\n'
        text = self.shells.wait_for(1, witness)
        assert text.count(witness) == 1
        return text

    def state(self, parked):
        rows = self.shells.request('list').splitlines()
        assert rows[0].split()[1] == self.shells.epoch
        assert [r.split()[2] for r in rows[2:]] == ['parked' if parked else 'live'] * 2
        assert self.model.parked == parked

    def check_draft(self):
        assert self.shells.request('capture', 0) == self.draft

    def check_job(self):
        assert (self.model.root / '.count').read_text().splitlines() == [
            str(i) for i in range(1, self.n + 1)]

    def exercise(self, stage, row):
        self.check_draft()
        row['draft'] = True
        receipt(stage, row, 'a', 'text a')
        typed = self.shells.wait_for(0, 'echo drafta\n')
        assert typed == self.draft.replace('echo draft\n', 'echo drafta\n')
        receipt(stage, row, 'BackSpace', 'backspace')
        assert self.shells.wait_for(0, 'echo draft\n') == self.draft
        row['edit'] = True
        row['step'] = 'live job'
        latest = self.advance()
        self.model.refresh()
        assert self.model.lines == [self.draft, latest]
        self.check_job()
        row['post'] = self.n
        paint(stage, row)
        assert not select([stage.proc.stdout], [], [], 0)[0], 'late extra receipt'
