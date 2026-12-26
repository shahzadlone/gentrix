"""Only run inside isolate.sh. The PTYs, raw output, profiles and IPC die with the sandbox."""
import ctypes as c
import errno
import fcntl
import os
import pty
import re
import select
import subprocess as sp
import termios
import time
from pathlib import Path

lib = c.CDLL('probes.so')
ptr, n, u16 = c.c_void_p, c.c_size_t, c.c_uint16
for name, result, *args in (
    ('vt_open', ptr, u16, u16, n), ('vt_responses', None, ptr, c.c_int),
    ('vt_state', c.c_bool, ptr, ptr, ptr, ptr), ('vt_text', n, ptr, u16, c.c_uint32, ptr, n),
    ('grid_resize', None, ptr, u16, u16), ('click', n, ptr, u16, u16, ptr),
    ('ghostty_terminal_vt_write', None, ptr, c.c_char_p, n), ('ghostty_terminal_free', None, ptr),
):
    fn = getattr(lib, name)
    fn.argtypes, fn.restype = args, result


def environment(name):
    home = Path('/home/lab') / name
    home.mkdir(mode=0o700)
    return dict(os.environ, HOME=str(home), XDG_RUNTIME_DIR=str(home),
                DISABLE_AUTOUPDATER='1', DISABLE_TELEMETRY='1',
                CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1', NO_PROXY='*')


class Pty:
    def __init__(self, name, env, args, cols=96, rows=26, cwd=None):
        self.name = name
        self.fd, slave = pty.openpty()
        self.vt = lib.vt_open(cols, rows, 10000)
        self.resize(cols, rows)
        lib.vt_responses(self.vt, self.fd)
        self.raw = bytearray()
        self.stages = []
        self.eof = False

        def session():
            os.setsid()
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        self.proc = sp.Popen(args, stdin=slave, stdout=slave, stderr=slave, env=env, cwd=cwd, preexec_fn=session)
        os.close(slave)

    def resize(self, cols, rows):
        self.cols, self.rows = cols, rows
        lib.grid_resize(self.vt, cols, rows)
        termios.tcsetwinsize(self.fd, (rows, cols))

    def screen(self):
        x, y, hist = u16(), u16(), n()
        lib.vt_state(self.vt, c.byref(x), c.byref(y), c.byref(hist))
        buf = (c.c_uint32 * 64)()
        lines = []
        for row in range(hist.value, hist.value + self.rows):
            text = []
            for col in range(self.cols):
                count = lib.vt_text(self.vt, col, row, buf, 64)
                text.append(''.join(map(chr, buf[:count])) if count else ' ')
            lines.append(''.join(text).rstrip())
        return '\n'.join(lines).rstrip()

    def click(self):
        buf = c.create_string_buffer(256)
        count = lib.click(self.vt, self.cols, self.rows, buf)
        if count:
            os.write(self.fd, buf[:count])
        return buf[:count] == b'\033[<0;9;6M\033[<0;9;6m'

    def take(self, label, marker='', seconds=5, quiet=0.12):
        # A redraw may split its marker across SGR sequences or PTY reads.
        start = len(self.raw)
        deadline = time.monotonic() + seconds
        while not self.eof and (left := deadline - time.monotonic()) > 0:
            if not select.select([self.fd], [], [], min(left, quiet))[0]:
                if len(self.raw) > start and (not marker or marker in self.screen()):
                    break
                continue
            try:
                chunk = os.read(self.fd, 65536)
            except OSError as exc:
                if exc.errno != errno.EIO:
                    raise
                chunk = b''
            if not chunk:
                self.eof = True
                break
            self.raw.extend(chunk)
            lib.ghostty_terminal_vt_write(self.vt, chunk, len(chunk))
        text = self.screen()
        if marker and marker not in text:
            raise RuntimeError(f'{self.name}: {label} missing {marker!r}; {len(self.raw)-start} bytes')
        path = f'/work/{self.name}.{label}'
        Path(path).write_bytes(memoryview(self.raw)[start:])
        self.stages.append(dict(label=label, path=path, cols=self.cols, rows=self.rows,
                                marker=marker, size=len(self.raw)-start))
        return text

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=1)
            except sp.TimeoutExpired:
                self.proc.kill()
        self.proc.wait()
        os.close(self.fd)
        lib.ghostty_terminal_free(self.vt)


def editor(name='Neovim'):
    Path('file.txt').write_text(''.join(f'row-{i:03}  wide 界  cafe\u0301\n' for i in range(1, 181)))
    program = ['nvim'] if name == 'Neovim' else ['vim', '-N', '-X', '-c', 'set ttymouse=sgr']
    p = Pty(name, environment(program[0]), program + ['-u', 'NONE', '-i', 'NONE', '-n',
            '--noplugin', '-c', 'set mouse=a laststatus=2 noshowcmd noruler', 'file.txt'])
    p.take('open', 'row-001')
    sent = p.click()
    os.write(p.fd, b':echo "clicked-" . line(".")\r')
    p.take('mouse', 'clicked-6')
    os.write(p.fd, b'90Gzt0iEDITED-\033:redraw!\r')
    p.take('edit', 'EDITED-row-090')
    p.resize(53, 13)
    p.take('narrow', 'EDITED-row-090')
    p.resize(104, 31)
    os.write(p.fd, b'\x0c')
    p.take('redraw', 'EDITED-row-090')
    os.write(p.fd, b':q!\r')
    p.take('exit')
    assert p.proc.wait(timeout=2) == 0 and sent
    p.close()
    return p.stages


APPS = {
    'OMP': ['omp', '--offline', '--no-session', '--no-tools'],
    'Claude Code': ['claude'],
    'Codex': ['codex'],
    'Gents': ['gents'],
}


def app(name):
    workspace = Path('/work') / name
    workspace.mkdir()
    p = Pty(name, environment(name.replace(' ', '-')), APPS[name], cwd=workspace)
    startup = {'OMP': 'v19.8.14', 'Claude Code': 'Unable to connect to Anthropic services',
               'Codex': 'Welcome to Codex', 'Gents': 'Gents home'}
    views = [p.take('open', startup[name], seconds=12, quiet=0.18)]
    if name in ('Codex', 'Gents'):
        key, expected = (b'\x1b[B', '> 2. Sign in') if name == 'Codex' else (b'scratch-home', 'scratch-home')
        os.write(p.fd, key)
        views.append(p.take('input', expected))
    if not p.eof:
        p.resize(64, 20)
        views.append(p.take('narrow', seconds=1.8, quiet=0.45))
    if not p.eof:
        p.resize(96, 26)
        views.append(p.take('restore', seconds=1.8, quiet=0.45))
    alive = p.proc.poll() is None
    p.close()
    return views, p.stages, alive


def mux(name):
    env = environment(name)
    if name == 'tmux':
        Path('tmux.conf').write_text('set -g mouse on\nset -g status off\nset -g history-limit 5000\n')
        start = ['tmux', '-f', '/work/tmux.conf', 'new', '-s', 'lab', 'python3 /study/pane.py']
        attach = ['tmux', 'attach', '-t', 'lab']
        dump = ['tmux', 'capture-pane', '-p', '-S', '-', '-t', 'lab']
        detach = ['tmux', 'detach-client', '-s', 'lab']
        stop = ['tmux', 'kill-session', '-t', 'lab']
    else:
        env['ZELLIJ_CONFIG_FILE'] = '/work/config.kdl'
        Path('config.kdl').write_text('pane_frames false\nshow_startup_tips false\n'
                                      'show_setup_screen false\nshow_release_notes false\nscroll_buffer_size 5000\n')
        start = ['zellij', '-s', 'lab']
        attach = ['zellij', 'attach', 'lab']
        dump = ['zellij', '-s', 'lab', 'action', 'dump-screen', '--full']
        detach = ['zellij', '-s', 'lab', 'action', 'detach']
        stop = ['zellij', 'kill-session', 'lab']

    def ctl(cmd):
        return sp.check_output(cmd, env=env, timeout=5)

    p = Pty(name, env, start)
    if name == 'zellij':
        p.take('shell', 'bash-', seconds=9)
        os.write(p.fd, b'exec python3 /study/pane.py\r')
    p.take('open', 'ONLINE', seconds=9)
    sent = p.click()
    mouse = re.search(r'CLICK-(\d+x\d+)', p.take('mouse', seconds=1))
    p.resize(68, 18)
    narrow = p.take('resize', 'ONLINE 68x')
    ctl(detach)
    p.take('detach')
    assert p.proc.wait(timeout=3) == 0
    p.close()
    Path(env['HOME'], 'signal').touch()
    ready = Path(env['HOME'], 'done')
    for _ in range(150):
        if ready.exists():
            break
        time.sleep(0.02)
    assert ready.exists()
    fresh = Pty(name + '-join', env, attach, 84, 22)
    screen = fresh.take('reattach', 'WHILE-AWAY', seconds=8)
    data = ctl(dump)
    old = len(re.findall(rb'LOG-[0-9]{4}', data))
    assert b'WHILE-AWAY' in data
    # Lose just the newly attached client, without a detach handshake.
    fresh.proc.kill()
    fresh.close()
    Path(env['HOME'], 'lost').touch()
    for _ in range(150):
        if Path(env['HOME'], 'ack').exists():
            break
        time.sleep(0.02)
    assert Path(env['HOME'], 'ack').exists()
    reconnect = Pty(name + '-loss', env, attach, 84, 22)
    loss = reconnect.take('reconnect', 'AFTER-LOSS', seconds=8)
    ctl(stop)
    reconnect.close()
    return p.stages, fresh.stages, dict(encoded=sent, mouse=mouse.group(1) if mouse else None,
        retained=old, loss='AFTER-LOSS' in loss, reconnectBytes=len(reconnect.raw),
        narrow=re.search(r'ONLINE (\d+x\d+)', narrow).group(1),
        joined=re.search(r'ONLINE (\d+x\d+)', screen).group(1), away='WHILE-AWAY' in screen)
