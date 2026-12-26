"""Run only against disposable local PTYs, projects and private runtime paths."""

import argparse
import ctypes
import json
import os
import platform
import pty
import select
import signal
import stat
import subprocess as sp
import sys
import tempfile
import termios
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from shutil import which

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / 'keeper'))
import trial
from trial import NOW, Stream, elapsed, memory, summary, until


def execute(root, *words, keys=b'', deny=None):
    result = sp.run([trial.BIN, '-d', root, *words], input=keys, capture_output=True, env={}, timeout=6)
    if deny is not None:
        assert result.returncode and deny.encode() in result.stderr, (words[0], result)
    else:
        assert result.returncode == 0, (words[0], result.stderr)
    return result.stdout.decode()


def process(stack, root, *words, stdin=sp.PIPE, stdout=sp.PIPE):
    p = stack.enter_context(sp.Popen([trial.BIN, '-d', root, *words], stdin=stdin, stdout=stdout,
                                      stderr=sp.PIPE, env={}))
    stack.callback(trial.terminate, p)
    return p


def ready(p, count, expected=None):
    assert select.select([p.stdout], [], [], 5)[0], 'missing readiness record'
    record = p.stdout.readline().decode().split()
    assert len(record) == 3 and record[0] == 'ready' and int(record[2]) == count, record
    assert expected is None or record[1] == expected
    return record[1]


class Lab:
    def __init__(self, stack, mode, count):
        self.stack = stack
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.project = self.root / 'private project'
        self.project.mkdir()
        self.mode = mode
        self.started = NOW()
        self.owner = process(stack, self.root, mode, str(count), self.project)
        self.epoch = ready(self.owner, count)
        self.node = None
        if mode == 'keeper':
            self.node = process(stack, self.root, 'node', self.epoch)
            ready(self.node, count, self.epoch)
        self.launch_ms = elapsed(self.started)

    def cli(self, *words, keys=b'', deny=None):
        return execute(self.root, *words, self.epoch, keys=keys, deny=deny)

    def send(self, pane, keys):
        assert self.cli('send', str(pane), keys=keys) == f'written {len(keys)}\n'

    def rows(self):
        lines = self.cli('list').splitlines()
        assert lines[0].split()[1] == self.epoch
        return [dict(zip(lines[1].split(), row.split(), strict=True)) for row in lines[2:]]

    def stop(self, by_signal=False):
        start = NOW()
        if by_signal:
            self.owner.terminate()
        else:
            assert self.cli('stop') == f'stopped {self.epoch}\n'
        assert self.owner.wait(timeout=4) == 0, self.owner.stderr.read()
        if self.node is not None and self.node.returncode is None:
            assert self.node.wait(timeout=4) == 0, self.node.stderr.read()
        until(lambda: all(not (self.root / name).exists() for name in ('view', 'control', 'issuer')),
              'socket cleanup')
        return elapsed(start)


@contextmanager
def lab(mode, count=2):
    with ExitStack() as stack:
        r = Lab(stack, mode, count)
        try:
            yield r
        finally:
            if r.owner.poll() is None:
                r.stop(by_signal=True)


def launch():
    assert b'Ctrl-]' in sp.check_output([trial.BIN, '--help'], env={}, timeout=2)
    with tempfile.TemporaryDirectory() as temp:
        d = Path(temp)
        d.chmod(0o755)
        execute(d, 'single', deny='0700')
        d.chmod(0o700)
        collision = d / 'control'
        collision.write_text('keep me')
        execute(d, 'start', '2', deny='non-endpoint')
        assert collision.read_text() == 'keep me'
        collision.unlink()
        project = d / 'disposable project'
        project.mkdir()
        first = execute(d, 'start', '2', project).split()[1]
        try:
            execute(d, 'start', '1', deny='in use')
            execute(d, 'recover', first, deny='already active')
            execute(d, 'name', '0', 'build', first)
            execute(d, 'name', '1', 'build', first, deny='duplicate')
            execute(d, 'name', '1', '0', first, deny='invalid')
            until(lambda: 'lab $' in execute(d, 'peek', 'build', first), 'detached shell')
            execute(d, 'send', 'build', first, keys=b'printf "%s" "$PWD" > pwd-proof\r')
            until(lambda: (project / 'pwd-proof').exists() and
                  (project / 'pwd-proof').read_text() == str(project), 'chosen cwd')
            for name in ('view', 'control', 'issuer'):
                info = (d / name).stat()
                assert stat.S_ISSOCK(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o077
        finally:
            execute(d, 'stop', first)
        second = execute(d, 'start').split()[1]
        try:
            assert first != second
            for action in [('stop',), ('terminate', '0'), ('send', '0'), ('capture', '0'), ('list',)]:
                execute(d, *action, first, deny='wrong-owner')
            assert 'running' in execute(d, 'list', second)
        finally:
            execute(d, 'stop', second)
        execute(d, 'recover', second, deny='unknown')
    return {'detached_start': True, 'private_sockets': 3, 'stale_epoch_denials': 5,
            'project_with_spaces': True, 'collision_preserved': True, 'duplicate_owner_refused': True}


def direct_grid(sample):
    """Read the same UTF-8 directly from the engine, bypassing PTY and keeper."""
    prefix = Path(os.environ.get('GHOSTTY_PREFIX', '/usr'))
    grid = HERE.parents[1] / 'terminal' / 'grid.c'
    with tempfile.TemporaryDirectory() as scratch:
        so = Path(scratch) / 'grid.so'
        sp.run(['cc', '-shared', '-fPIC', f'-I{prefix}/include', str(grid), f'-L{prefix}/lib',
                f'-Wl,--disable-new-dtags,-rpath,{prefix}/lib', '-lghostty-vt', '-o', so], check=True)
        lib = ctypes.CDLL(str(so))
        lib.vt_open.restype = ctypes.c_void_p
        vt = ctypes.c_void_p(lib.vt_open(80, 24, ctypes.c_size_t(0)))
        try:
            raw = sample.encode()
            lib.ghostty_terminal_vt_write(vt, raw, ctypes.c_size_t(len(raw)))
            cell = (ctypes.c_uint32 * len(sample))()
            lib.vt_text.restype = ctypes.c_size_t
            return ''.join(chr(scalar) for col in range(4)
                           for scalar in cell[:lib.vt_text(vt, col, 0, cell, ctypes.c_size_t(len(cell)))])
        finally:
            lib.ghostty_terminal_free(vt)


def controls(mode):
    with lab(mode) as r:
        r.cli('name', '0', 'build')
        view = Stream(r, 'build', observer=True)
        before = view.expect('lab $')
        for command in ('name shadow', 'park', 'resume', f'terminate-v1 {r.epoch}', f'stop-v1 {r.epoch}'):
            assert view.ask(command) == 'observer', command
        r.cli('resize', 'build', '80', '24')
        r.cli('resize', 'build', '9', '24', deny='outside')
        r.send('build', b'stty size\r')
        sized = view.expect('\n24 80\nlab $')
        assert (sized.cols, sized.rows) == (80, 24)
        r.send('build', b'python3 -c \'print(chr(0x754c)+"A"+chr(769)*70+"Z")\'\r')
        raw = '\u754cA' + '\u0301' * 70 + 'Z'
        cluster = direct_grid(raw)
        assert cluster.startswith('\u754cA' + '\u0301' * 32) and cluster.endswith('Z')
        view.expect('\n' + cluster + '\nlab $')
        reader = Stream(r, 'build')
        tag, _, _, data = reader.ask(f'tail {sized.offset}').split()
        assert tag == 'tail' and raw.encode() in bytes.fromhex(data)
        reader.close()
        capture = r.cli('capture', 'build')
        assert '\x1b' not in capture and capture.count('\n') == 24
        assert capture == r.cli('peek', '0') and cluster in capture
        assert cluster not in r.cli('capture', '1')
        repaint = r.cli('attach', '0', keys=b'\x1d')
        assert cluster in repaint and '\x1b[?1049h' not in repaint
        # Interrupt a script before EOF; never send an implicit newline or repeat a prefix.
        producer = process(r.stack, r.root, 'send', 'build', r.epoch)
        draft = b'printf done >> ledger'
        producer.stdin.write(draft)
        producer.stdin.flush()
        partial = view.expect(draft.decode())
        trial.terminate(producer)
        view.expect(draft.decode(), lambda s: s.writer > partial.writer)
        r.cli('park', 'build')
        parked = view.get()
        r.cli('send', 'build', keys=b'\r', deny='parked')
        r.cli('resize', 'build', '60', '20', deny='parked')
        assert r.rows()[0]['STATE'] == 'parked'
        recover_ms = None
        if r.node:
            trial.terminate(r.node)
            view.expect(draft.decode(), lambda s: s.writer > parked.writer)
            r.cli('peek', 'build', deny='unknown')
            start = NOW()
            assert r.cli('recover').split() == ['ready', r.epoch, '2']
            assert r.rows()[0]['STATE'] == 'parked'
            recover_ms = elapsed(start)
        after = view.get()
        assert (before.shell, partial.offset, partial.x, partial.y, partial.text) == (
            after.shell, after.offset, after.x, after.y, after.text)
        assert not (r.project / 'ledger').exists()
        r.cli('resume', 'build')
        r.send('build', b'\r')
        until(lambda: (r.project / 'ledger').exists() and (r.project / 'ledger').read_bytes() == b'done',
              'explicit submit')
        # A clientless producer must keep advancing even while both grants are parked.
        r.send('1', b'while ! test -f gate; do sleep .01; done; echo $((137*53)); touch printed\r')
        r.cli('park', '1')
        view.close()
        (r.project / 'gate').touch()
        until(lambda: (r.project / 'printed').exists(), 'clientless output witness')
        until(lambda: '\n7261\nlab $' in r.cli('capture', '1'), 'parked output')
        assert r.rows()[1]['STATE'] == 'parked'
        assert (r.project / 'ledger').read_bytes() == b'done'
        r.stop()
        return {'kernel_size': [80, 24], 'capture_rows': capture.count('\n'),
                'combining_marks': {'raw': raw.count('\u0301'), 'direct_grid': cluster.count('\u0301'),
                                    'capture': capture.count('\u0301')},
                'observer_denials': 5, 'draft_offset_delta': after.offset - partial.offset,
                'ledger': 'done', 'restored_same_shell': True, 'parked_result': 7261,
                'node_to_list_ms': recover_ms}


def keyboard(mode):
    with lab(mode, 1) as r:
        view = Stream(r, observer=True)
        first = view.expect('lab $')
        master, slave = pty.openpty()
        r.stack.callback(os.close, master)
        r.stack.callback(os.close, slave)
        original = termios.tcgetattr(slave)
        termios.tcsetwinsize(slave, (24, 80))

        def restored():
            assert termios.tcgetattr(slave) == original
            data = bytearray()
            while select.select([master], [], [], 0)[0]:
                data.extend(os.read(master, 8192))
            assert data.startswith(b'\x1b[?1049h') and data.endswith(b'\x1b[?1049l')

        def connect(verb):
            before = view.get()
            client = process(r.stack, r.root, verb, '0', r.epoch, stdin=slave, stdout=slave)
            view.expect('lab $', lambda s: s.writer > before.writer and s.size > before.size)
            assert not termios.tcgetattr(slave)[3] & termios.ICANON
            return client

        a = connect('attach')
        view.expect('lab $', lambda s: (s.cols, s.rows) == (80, 24))
        termios.tcsetwinsize(slave, (30, 91))
        a.send_signal(signal.SIGWINCH)
        view.expect('lab $', lambda s: (s.cols, s.rows) == (91, 30))
        os.write(master, b'stty size\r')
        view.expect('\n30 91\nlab $')
        assert (r.rows()[0]['WRITER'], r.rows()[0]['SIZE']) == ('held', 'held')
        os.write(master, b'printf OK > raw-receipt')
        view.expect('printf OK > raw-receipt')
        r.cli('park', '0')
        assert a.wait(timeout=3) != 0 and b'revoked' in a.stderr.read()
        restored()
        assert not (r.project / 'raw-receipt').exists()
        b = connect('restore')
        os.write(master, b'\r\x1d')
        assert b.wait(timeout=3) == 0
        restored()
        until(lambda: (r.project / 'raw-receipt').exists() and (r.project / 'raw-receipt').read_bytes() == b'OK',
              'coalesced submit and detach')
        c = connect('attach')
        r.cli('resize', '0', '74', '22')
        row = r.rows()[0]
        assert (row['WRITER'], row['SIZE'], row['GRID']) == ('held', 'free', '74x22')
        os.write(master, b'sleep 20\r')
        # TIOCGPGRP changes before the Bash child has exec'd its utility.
        # Do not interrupt the transient fork with inherited signal handling.
        fg = view.expect('sleep 20', lambda s: s.fg > 0 and s.shell != s.fg).fg
        until(lambda: Path(f'/proc/{fg}/comm').read_text().strip() == 'sleep', 'foreground exec')
        os.write(master, b'\x03')
        view.expect('lab $', lambda s: s.fg == s.shell == first.shell)
        os.write(master, b'echo code-$?\r')
        view.expect('\ncode-130\nlab $')
        c.terminate()
        assert c.wait(timeout=3) == 0
        restored()
        final = r.rows()[0]
        assert final['WRITER'] == final['SIZE'] == 'free'
        watcher = process(r.stack, r.root, 'observe', '0', r.epoch)
        assert select.select([watcher.stdout], [], [], 3)[0] and b'lab $' in watcher.stdout.read1(4096)
        r.stop(by_signal=True)
        assert watcher.wait(timeout=3) == 0
        return {'winsize': '91×30', 'resize_without_stealing_input': '74×22', 'foreground_interrupt': 'Ctrl-C',
                'termios_restored': ['park', 'Ctrl-]', 'SIGTERM'], 'combined_submit_detach': 'OK',
                'owner_term_observer_exit': 0}


def termination(mode):
    with lab(mode) as r:
        def resistant(pane):
            # Different process groups in the same shell session, both ignoring HUP.
            view = Stream(r, pane, True)
            shell = view.expect('lab $').shell
            cmd = f'(trap "" HUP TERM; exec sleep 60) & echo $! > child-{pane}; trap "" HUP TERM; sleep 60\r'
            r.send(pane, cmd.encode())
            state = view.expect('sleep 60', lambda s: s.fg > 0 and s.fg != shell)
            bg = int((r.project / f'child-{pane}').read_text())
            assert os.getsid(bg) == os.getsid(state.fg) == shell
            assert len({shell, os.getpgid(bg), state.fg}) == 3
            def ignores_hup(pid):
                mask = next(line for line in Path(f'/proc/{pid}/status').read_text().splitlines()
                            if line.startswith('SigIgn:'))
                return int(mask.split()[1], 16) & 1
            until(lambda: ignores_hup(bg) and ignores_hup(state.fg), 'HUP-resistant groups')
            handles = [os.pidfd_open(pid) for pid in (shell, bg, state.fg)]
            for fd in handles:
                r.stack.callback(os.close, fd)
            view.close()
            return handles

        first, second = resistant(0), resistant(1)
        r.cli('terminate', '0')
        until(lambda: len(select.select(first, [], [], 0)[0]) == 3, 'targeted termination')
        until(lambda: r.rows()[0]['STATUS'] == 'signal:9' and r.rows()[0]['DRAINED'] == '1', 'final drain')
        assert not select.select(second, [], [], 0)[0]
        assert 'sleep 60' in r.cli('capture', '0')
        r.cli('send', '0', keys=b'\r', deny='closed')
        stop_ms = r.stop()
        until(lambda: len(select.select(second, [], [], 0)[0]) == 3, 'HUP-resistant shutdown')
        return {'targeted_exits': 3, 'unrelated_exits': 0, 'stop_exits': 3,
                'shutdown_ms': stop_ms, 'final_screen': 'retained'}


def orphan(mode):
    # The shell's exit is known, but another process in its session still
    # holds the PTY slave and ignores HUP. Forced close must remain possible.
    with lab(mode, 1) as r:
        (r.project / 'child.py').symlink_to(trial.HERE / 'child.py')
        view = Stream(r, observer=True)
        first = view.expect('lab $')
        leader = os.pidfd_open(first.shell)
        r.stack.callback(os.close, leader)
        r.send('0', b'exec python3 child.py exit-first\r')
        view.expect('', lambda s: s.status == 'exit:31' and not s.drained)
        until(lambda: (r.project / 'witness').exists() and 'holding' in (r.project / 'witness').read_text(),
              'descendant still holding slave')
        assert select.select([leader], [], [], 0)[0]
        r.cli('terminate', '0')
        final = view.expect('', lambda s: s.status == 'exit:31' and s.drained)
        assert 'LATE-OUTPUT' not in final.text
        assert not Path(f'/proc/{first.shell}').exists()
        r.stop()
        return {'status': final.status, 'closed_slave': True, 'leader_reaped': True}


def fanout(mode):
    count = 30
    with lab(mode, count) as r:
        initial = r.rows()
        assert len(initial) == count
        shells = [int(row['SHELL']) for row in initial]
        assert len(set(shells)) == count
        for i in range(count):
            peer = Stream(r, i, True)
            peer.expect('lab $')
            peer.close()
        services = [r.owner.pid] + ([r.node.pid] if r.node else [])
        idle = memory(services)
        bash = memory(shells)

        def roundtrip(index):
            pane = str(index)
            r.cli('resize', pane, '80', '24')
            start = NOW()
            r.send(pane, f'echo RESULT-$(({index}+700))\r'.encode())
            expected = f'RESULT-{index + 700}'
            def capture():
                text = r.cli('capture', pane)
                return text if f'\n{expected}\nlab $' in text else None
            observed = until(capture, expected)
            assert observed.count('\n') == 24
            assert [line for line in observed.splitlines() if line.startswith('RESULT-')] == [expected]
            return elapsed(start)

        with ThreadPoolExecutor(max_workers=4) as pool:
            samples = list(pool.map(roundtrip, range(count)))
        final = r.rows()
        assert all(row['GRID'] == '80x24' and row['STATUS'] == 'running' for row in final)
        assert [int(row['SHELL']) for row in final] == shells
        assert all(row['WRITER'] == row['SIZE'] == 'free' for row in final)
        drain = r.stop()
        return {'panes': count, 'workers': 4, 'launch_ms': r.launch_ms, 'stop_ms': drain,
                'transport': {'ms': samples, **summary(samples)}, 'idle_services': idle, 'idle_shells': bash}


def manifest():
    env = dict(os.environ, PKG_CONFIG_PATH=str(Path(os.environ.get('GHOSTTY_PREFIX', '/usr')) / 'lib/pkgconfig'))
    versions = {'linux': platform.release(), 'arch': platform.machine(), 'python': platform.python_version()}
    for command in ['rustc -V', 'bash --version', 'vim --version', 'less --version', 'tmux -V',
                    'pkg-config --modversion libghostty-vt']:
        words = command.split()
        versions[words[0] if words[0] != 'pkg-config' else 'ghostty'] = sp.check_output(
            words, text=True, env=env).splitlines()[0]
    return versions


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('binary', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError('Run without -O; this replay uses assertions')
    trial.BIN = args.binary.resolve(strict=True)
    assert which('tmux') and which('less') and which('vim')
    assert ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0  # Reap detached fixture children here.
    result = {'build': manifest(), 'launch': launch()}
    for mode in ('keeper', 'single'):
        result[mode] = {}
        for case in (controls, keyboard, termination, orphan, fanout, trial.lifecycle, trial.loss,
                     trial.terminal, trial.exit_order, trial.workloads):
            print(mode, case.__name__, flush=True)
            result[mode][case.__name__] = case(mode)
            try:
                while os.waitpid(-1, 0)[0]:
                    pass
            except ChildProcessError:
                pass
    args.destination.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')
