"""Compare foreground delivery with 32 hidden PTYs on the same keeper."""

import json
import os
import sqlite3
import subprocess as sp
import sys
import traceback
from contextlib import ExitStack, closing
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

from PIL import ImageChops
from feed import BATCH, rows

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / 'workspace'), str(HERE.parents[3])]
from keeper.trial import Stream, memory, until
from launch import HOSTS, Session, command, process
from probe import Run, Surface, clock, cpu_sample, ms, resources
from shells import Shells

COUNT = 34
WIDTH = len(rows(1, 0, 1))
POLICIES = ['quiet', 'scoped', 'sweep']
TEXT = 'abcdefghjkmn'


class Pair(Session):
    """Open the first two of a fresh fleet instead of restoring a two-pane owner."""

    def reconcile(self):
        records = self.shells.request('list').splitlines()[2:]
        assert len(records) == COUNT and all(r.split()[2] == 'live' for r in records)


def workspace(stack, root, keeper):
    root.mkdir(mode=0o700)
    (root / 'feed.py').symlink_to(HERE / 'feed.py')
    owner = Shells.start(root / 'owner', keeper, COUNT, root)
    stack.callback(owner.request, 'stop')
    with closing(sqlite3.connect(root / 'layout.sqlite')) as db, db:
        db.execute('CREATE TABLE view (id INTEGER PRIMARY KEY, data TEXT NOT NULL)')
        db.execute('INSERT INTO view VALUES(1,?)', (json.dumps(dict(epoch=owner.epoch, project=str(root))),))
    m = stack.enter_context(closing(Pair(root, keeper)))
    rig = SimpleNamespace(stack=stack, root=owner.directory, epoch=owner.epoch)
    wires = [Stream(rig, i, observer=(i == 0)) for i in range(COUNT)]
    for i, w in enumerate(wires[1:], 1):
        w.grant()
        w.key(f'exec python3 -ISB feed.py {i}\r')
    for w in wires[1:]:
        w.expect('armed')
    ids = [w.first.shell for w in wires]
    assert len(set(ids)) == COUNT and all(os.getsid(pid) == pid for pid in ids)
    parent, = {int(Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[1]) for pid in ids}
    owner.request('send', 0, data=b'printf ')
    wires[0].expect('lab $ printf')
    m.refresh()
    return m, wires, parent


def snapshot(wires):
    grids = [w.get() for w in wires]
    for w, g in zip(wires, grids):
        assert g.status == 'running' and not g.drained and not g.evicted
        assert (g.epoch, g.shell, g.fg) == (w.first.epoch, w.first.shell, w.first.shell)
    return [g.offset for g in grids]


def verify_tail(i, wire, base):
    # The producer reports its total on the same PTY, after all of its rows.
    grid = wire.expect('paused ')
    n = int(grid.text.rstrip().split()[-1])
    trailer = b'paused %09d\r\n' % n
    assert n >= BATCH * 4 and not n % BATCH
    assert grid.offset - base == n * WIDTH + len(trailer)
    last = rows(i, n - 128, 128) + trailer
    start = grid.offset - len(last)
    tag, low, high, payload = wire.ask(f'tail {start}').split()
    assert (tag, int(low), int(high)) == ('tail', start, grid.offset)
    assert bytes.fromhex(payload) == last
    assert grid.text.rstrip().splitlines()[-9:] == last.decode().splitlines()[-9:]
    return n


def compare(stage, sample, prior, changed):
    actual = stage.s.grab(264, 111, 1070, 742)
    reference = stage.pic.crop((264, 111, 1334, 853))
    diff = ImageChops.difference(actual, reference)
    peak = max(hi for _, hi in diff.getextrema())
    assert peak <= 4, ('pane readback', peak)
    sample['peak_error'] = max(sample['peak_error'], peak)
    if prior is not None:
        delta = ImageChops.difference(actual, prior).convert('L')
        counts = [sum(delta.crop((x, 0, x + 530, 742)).histogram()[32:]) for x in (0, 540)]
        assert counts[changed] > 8 and not counts[1 - changed], (changed, counts)
        sample['changed_px'][changed].append(counts[changed])
    return actual


def tick(wire, base, last):
    def fresh():
        grid = wire.get()
        n, partial = divmod(grid.offset - base, WIDTH)
        if partial or n <= last:
            return None
        # Last row is blank after CRLF. Verify every visible record before paint.
        assert grid.text.splitlines() == rows(1, n - grid.rows + 1, grid.rows - 1).decode().splitlines() + ['']
        return grid.text, n
    return until(fresh, 'visible job did not advance')


def trial(stage, wires, parent, policy, draft, sample):
    m = stage.m
    active = wires[1:2] if policy == 'quiet' else wires[1:]
    base = snapshot(wires)
    for wire in active:
        wire.key('g')
    for i, wire in enumerate(active, 1):
        until(lambda: wire.get().offset >= base[i] + BATCH * WIDTH * 4, 'start producing')
    m.lines[1], shown = tick(wires[1], base[1], 0)
    stage.render()
    prior = compare(stage, sample, None, None)
    before = snapshot(wires)
    begin = cpu_sample(parent)
    client = clock(stage.proc.pid)
    start = monotonic()
    for ch in TEXT:
        draft += ch
        key = monotonic()
        stage.key(ch, 'text ' + ch)
        prompt = wires[0].expect('lab $ printf ' + draft)
        assert prompt.text.strip() == 'lab $ printf ' + draft and prompt.x == 13 + len(draft)
        m.lines[0] = prompt.text
        ready = ms(key)
        if policy == 'sweep':
            for wire in wires[2:]:
                wire.get()
        collected = ms(key)
        # Deliberately keep the last displayed job grid during foreground input.
        stage.render()
        visible = ms(key)
        prior = compare(stage, sample, prior, 0)
        sample['key_ms'].append([stage.row['events'][-1][1], ready, round(collected - ready, 2), visible])
        paint = monotonic()
        m.lines[1], now = tick(wires[1], base[1], shown)
        stage.render()
        sample['job_ms'].append(ms(paint))
        prior = compare(stage, sample, prior, 1)
        sample['advanced_rows'].append(now - shown)
        shown = now
    sample['elapsed_ms'] = ms(start)
    sample['client_cpu_ms'] = round(1000 * (clock(stage.proc.pid) - client))
    end = cpu_sample(parent)
    sample['owner_cpu_ms'] = round((end[parent] - begin[parent]) * 1000 / os.sysconf('SC_CLK_TCK'))
    after = snapshot(wires)
    for wire in active:
        wire.key('p')
    sample['hidden_bytes'] = [b - a for a, b in zip(before[2:], after[2:])]
    assert all((n > 0 if policy != 'quiet' else n == 0) for n in sample['hidden_bytes'])
    sample['verified_rows'] = [verify_tail(i, w, base[i]) for i, w in enumerate(active, 1)]
    sample['owner_kib'] = memory([parent])['pss_kib']
    sample['client'] = resources(stage.proc.pid)
    assert not (m.root / 'receipt').exists()
    return draft


def run(root, release, keeper, screen, name, order, row, log):
    with ExitStack() as stack:
        m, wires, parent = workspace(stack, root, keeper)
        row['phase'] = 'open'
        args = command(name, release)
        if name == 'floem':
            args = ['env', 'FLOEM_FORCE_TINY_SKIA=1', *args]
        proc = stack.enter_context(process(args, log))
        s = Run(screen, m, None, {'phase': 'keys', 'frames': [], 'events': []}, proc)
        s.render()
        s.host.focus()
        s.render()
        draft = ''
        for mode in order:
            row['phase'] = mode
            sample = row['samples'][mode] = dict(key_ms=[], job_ms=[], advanced_rows=[], peak_error=0, changed_px=[[], []])
            draft = trial(s, wires, parent, mode, draft, sample)
        row['phase'] = 'submit'
        m.shells.request('send', 0, data=b' >> receipt')
        wires[0].expect('printf ' + draft + ' >> receipt')
        s.key('Return', 'enter')
        wires[0].expect('\nlab $')
        assert (root / 'receipt').read_text() == draft
        snapshot(wires)
    row['phase'] = 'complete'


def main(out, release, keeper, names):
    assert os.environ['GENTRIX_BACKEND'] == 'xvfb'
    assert os.environ['DISPLAY'] == os.environ['GENTRIX_PRIVATE_DISPLAY'] == ':842'
    if not __debug__:
        raise RuntimeError('checking requires Python assertions')
    results = dict(sessions=COUNT, batch=BATCH, width=WIDTH, keys=len(TEXT), runs={})
    screen = Surface()
    with (out / 'private.log').open('w') as log:
        for idx, name in enumerate(names or HOSTS):
            if name not in HOSTS:
                raise ValueError(name)
            row = results['runs'][name] = dict(phase='fleet', samples={})
            k = idx % len(POLICIES)
            order = POLICIES[k:] + POLICIES[:k]
            if idx // len(POLICIES) % 2:
                order.reverse()
            try:
                run(out / name, release, keeper, screen, name, order, row, log)
            except (AssertionError, RuntimeError, OSError, ValueError, sp.SubprocessError) as exc:
                traceback.print_exc(file=log)
                log.flush()
                row['error'] = type(exc).__name__
            print(name, row['phase'], row.get('error', ''), flush=True)
            (out / 'results.json').write_text(json.dumps(results, separators=(',', ':')) + '\n')
    screen.conn.close()


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:4]), sys.argv[4:])
