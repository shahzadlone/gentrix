"""Hard loss, parked input timeout, and Electron renderer-only loss on disposable hosts."""

from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
from select import select
import signal
import subprocess as sp
from time import monotonic

from fixture import (ERRORS, HOSTS, Pair, Session, Surface, arguments, command,
                     failure, inject, ms, paint, process, receipt, record, view, wait_for)
from measure import cpu_sample


@contextmanager
def victim(argv, log):
    # Only this new process group receives fault signals. The keeper, controller,
    # X server and DBus daemon are outside it.
    with sp.Popen(argv, stdin=sp.PIPE, stdout=sp.PIPE, stderr=log,
                  cwd=os.environ['HOME'], start_new_session=True) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=4)


def renderer_only(proc, row):
    # Descendants only, including Chromium's zygote children; no process-name
    # search. Pin each role to a pidfd and require membership in our session.
    with ExitStack() as scope:
        renderers = []
        for child in cpu_sample(proc.pid):
            if child == proc.pid:
                continue
            try:
                fd = os.pidfd_open(child)
                scope.callback(os.close, fd)
                args = Path(f'/proc/{child}/cmdline').read_bytes().split(b'\0')
                if b'--type=renderer' in args:
                    assert os.getsid(child) == proc.pid
                    renderers.append(fd)
            except (FileNotFoundError, ProcessLookupError):
                continue
        row['renderers'] = len(renderers)
        assert renderers
        for fd in renderers:
            signal.pidfd_send_signal(fd, signal.SIGKILL)
        for fd in renderers:
            assert select([fd], [], [], 3)[0]
        row['parent_alive'] = proc.poll() is None


def once(pair, stage, row):
    root = pair.model.root
    # Replace the not-yet-submitted command via the keeper, then submit exactly
    # once using a real native Enter. A replay into read -e would create .sent.
    (root / '.once').write_text(
        'echo $$ >>.accepted\n'
        'echo started-$$\n'
        'IFS= read -r -e -p "note: " -i "echo draft" reply\n'
        'echo "$reply" >>.sent\n')
    pair.shells.request('send', 0, data=b'\x15. .once')
    pair.shells.wait_for(0, '. .once\n')
    pair.model.refresh()
    paint(stage, row)
    stage.host.focus()
    paint(stage, row)
    receipt(stage, row, 'Return', 'enter')
    row['step'] = 'accepted'
    pair.draft = pair.shells.wait_for(0, 'note: echo draft\n')
    pair.model.refresh()
    check_effect(pair)
    if row['fault'] != 'kill':
        paint(stage, row)
        assert receipt(stage, row, 'F8', 'f8') == 'park'
        paint(stage, row)
        pair.state(True)
        receipt(stage, row, 'x', 'text x')
        pair.check_draft()
    row['baseline'] = pair.n


def check_effect(pair):
    root = pair.model.root
    accepted = (root / '.accepted').read_text().splitlines()
    assert len(accepted) == 1 and f'\nstarted-{accepted[0]}\n' in pair.draft
    assert not (root / '.sent').exists()


def loss(stage, row):
    proc = stage.proc
    fault = row['fault']
    row['step'] = 'inject'
    if fault == 'timeout':
        os.killpg(proc.pid, signal.SIGSTOP)
        status = Path(f'/proc/{proc.pid}/status')
        wait_for(lambda: 'State:\tT' in status.read_text(), 'host stopped', 2)
    if fault == 'renderer':
        renderer_only(proc, row)
    if fault == 'crash':
        # Use Electron's own API to address this one displayed webContents.
        gone = Path.home() / 'gone'
        proc.send_signal(signal.SIGUSR2)
        wait_for(lambda: gone.exists() and gone.stat().st_size, 'render-process-gone', 4)
        reason = gone.read_text()
        assert reason in ('crashed', 'killed', 'abnormal-exit')
        row['reported'] = reason
        row['parent_alive'] = proc.poll() is None
    if fault != 'kill':
        row['step'] = 'timed input'
        assert proc.poll() is None
        start = monotonic()
        inject(stage, 'F9')
        row['timeout'] = not select([proc.stdout], [], [], 2)[0]
        row['wait_ms'] = ms(start)
        assert row['timeout']
        # Separate the input deadline from the grace period. Never thaw the
        # queued F9, resend it, or infer that a hung client accepted it.
        proc.stdin.close()
        try:
            proc.wait(timeout=.2)
            row['graceful'] = True
        except sp.TimeoutExpired:
            row['graceful'] = False
    if proc.poll() is None:
        os.killpg(proc.pid, signal.SIGKILL)
    row['exit'] = proc.wait(timeout=4)
    if fault in ('timeout', 'kill'):
        assert row['exit'] == -signal.SIGKILL
    wait_for(lambda: stage.host.window not in stage.s.root.query_tree().children,
             'old window gone', 4)


def experiment(screen, log, root, release, keeper, row):
    name = row['host']
    row['step'] = 'setup'
    with ExitStack() as scope:
        pair = Pair(scope, root, keeper)
        pair.advance()
        argv = command(name, release)
        original = argv
        if row['fault'] == 'crash':
            assert name == 'electron'
            argv = [*original[:-1], str(Path(__file__).with_name('crash.cjs')), original[-1]]
        with victim(argv, log) as proc:
            stage = view(screen, pair.model, proc)
            once(pair, stage, row)
            loss(stage, row)
        # Reconstruct using disk state and the pinned keeper, not the previous
        # view or a text snapshot. Exercise the job even with no client alive.
        start = monotonic()
        pair.model.close()
        row['step'] = 'detached'
        parked = row['fault'] != 'kill'
        pair.state(parked)
        pair.check_draft()
        detached = pair.advance()
        row['detached'] = pair.n
        check_effect(pair)
        row['step'] = 'reopen'
        pair.model = Session(root, keeper)
        scope.callback(pair.model.close)
        assert pair.model.shells.epoch == pair.shells.epoch
        pair.state(parked)
        row['same_keeper'] = True
        row['still_parked'] = pair.model.parked
        next_proc = scope.enter_context(process(original, log))
        stage = view(screen, pair.model, next_proc)
        paint(stage, row)
        stage.host.focus()
        paint(stage, row)
        row['reopen_ms'] = ms(start)
        if parked:
            receipt(stage, row, 'x', 'text x')
            pair.check_draft()
            pair.state(True)
            # A *new* user decision via Recover tab, never replay of the F9.
            row['step'] = 'recover click'
            assert stage.click(102, 846) == 'recover'
            paint(stage, row)
        pair.state(False)
        assert pair.model.lines == [pair.draft, detached]
        row['visible_ms'] = ms(start)
        pair.exercise(stage, row)
        check_effect(pair)
        row['one_effect'] = True
        row['ready_ms'] = ms(start)
        row['step'] = 'finished'


def main(root, release, keeper):
    screen = Surface()
    with ExitStack() as scope:
        scope.callback(screen.conn.close)
        log = scope.enter_context((root / 'private.log').open('w'))
        out = scope.enter_context((root / 'samples.jsonl').open('x'))
        cases = [(name, ('kill', 'timeout')[(i + block) % 2])
                 for block in range(2) for i, name in enumerate(HOSTS)]
        cases.append(('electron', 'renderer'))
        if os.getenv('GENTRIX_RETURN_CRASH'):
            cases = [('electron', 'crash')]
        for name, fault in cases:
            row = dict(host=name, fault=fault)
            try:
                experiment(screen, log, root / (name + '-' + fault), release, keeper, row)
            except ERRORS as exc:
                failure(row, exc, log)
            record(out, row)
            print(name, fault, row['step'], flush=True)


if __name__ == '__main__':
    main(*arguments())
