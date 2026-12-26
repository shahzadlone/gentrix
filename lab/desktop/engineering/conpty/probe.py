"""Run with Python on Windows. Linux --preflight uses real PTYs, not ConPTY."""

from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import signal
import subprocess as sp
import sys
from threading import Thread
from time import monotonic


PYTHON = [sys.executable, '-I', '-S', '-B']
SELF = [*PYTHON, str(Path(__file__).resolve())]
INITIAL = (86, 24)
RESIZED = (107, 31)
VT = re.compile(rb'\x1b(?:\[[0-?]*[ -/]*[@-~]|\].*?(?:\x07|\x1b\\))', re.S)
READY = re.compile(rb'OPEN:(\d+):(\d+)x(\d+);')
DRAFT = re.compile(rb'draft[0-9a-f]{12}')
REPLY = re.compile(rb'ACCEPT:\d+:\d+x\d+:\w+;')

# Both jobs use their terminal's own line editor. Neither sees the draft until
# Enter. Hold the final frame until the replacement has verified the reply.
PY_JOB = '''
import os, sys
if not (sys.stdin.isatty() and sys.stdout.isatty()):
    sys.exit(2)
def stamp():
    w, h = os.get_terminal_size()
    return f'{os.getpid()}:{w}x{h}'
print('OPEN:' + stamp() + ';', flush=True)
line = sys.stdin.readline().rstrip('\\r\\n')
print('ACCEPT:' + stamp() + ':' + line + ';', flush=True)
sys.exit(0 if sys.stdin.readline().strip() == 'close' else 3)
'''
SH_JOB = r'''
set -e
[ -t 0 ] || exit 41
[ -t 1 ] || exit 42
command -v stty >/dev/null || exit 121
stamp() {
    set -- $(stty size)
    printf '%s:%sx%s' "$$" "$2" "$1"
}
before=$(stamp)
printf 'OPEN:%s;\n' "$before"
IFS= read -r line
# Resize propagation through wsl.exe to the Linux PTY is asynchronous.
after=$(stamp)
n=0
while [ "$before" = "$after" ] && [ "$n" -lt 20 ]; do
    sleep 0.1
    after=$(stamp)
    n=$((n+1))
done
printf 'ACCEPT:%s:%s;\n' "$after" "$line"
IFS= read -r last
[ "$last" = close ]
'''


class Failure(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Failure(reason)


def frontend(role):
    # Each fresh process receives only the keeper's terminal replay. In
    # particular the replacement isn't supplied the first writer's token.
    replay = bytes.fromhex(input())
    ready = READY.search(replay)
    require(ready and tuple(map(int, ready.groups()[1:])) == INITIAL, 'initial_size')
    require(not REPLY.search(replay), 'early_submission')
    challenge = os.urandom(6).hex().encode()
    if role == 'first':
        keys = expected = b'draft' + challenge
    else:
        draft = DRAFT.search(replay)
        require(draft, 'no_draft')
        keys = b'plus' + challenge + b'\r'
        expected = b'ACCEPT:%s:%dx%d:%s%s;' % (ready[1], *RESIZED, draft[0], keys[:-1])
    print(keys.hex(), flush=True)
    update = bytes.fromhex(input())
    require(expected in update, 'receipt_mismatch')


@contextmanager
def posix_terminal(argv, columns, rows):
    import pty
    import termios

    master, slave = pty.openpty()
    try:
        def resize(w, h):
            termios.tcsetwinsize(master, (h, w))

        try:
            resize(columns, rows)
            job = sp.Popen(argv, stdin=slave, stdout=slave, stderr=slave)
        finally:
            os.close(slave)

        def wait(ms):
            try:
                return job.wait(timeout=ms / 1000)
            except sp.TimeoutExpired:
                return None

        try:
            yield master, master, wait, resize
        finally:
            if job.poll() is None:
                job.kill()
                job.wait()
    finally:
        os.close(master)


class Output:
    # Read independently through ClosePseudoConsole, including its final frame.
    def __init__(self, fd):
        self.queue = Queue()
        self.raw = bytearray()
        self.reader = Thread(target=self.drain, args=(os.dup(fd),), daemon=True)
        self.reader.start()

    def drain(self, fd):
        try:
            while chunk := os.read(fd, 4096):
                self.queue.put(chunk)
        except OSError as exc:
            if not (os.name == 'posix' and exc.errno == errno.EIO):
                self.queue.put(exc)
        finally:
            os.close(fd)
            self.queue.put(None)

    def until(self, pattern, wait, reason, seconds=6):
        deadline = monotonic() + seconds
        offset = len(self.raw)
        while monotonic() < deadline:
            try:
                chunk = self.queue.get(timeout=0.1)
            except Empty:
                if wait(0) is not None:
                    break
                continue
            if chunk is None:
                break
            if isinstance(chunk, OSError):
                raise chunk
            self.raw.extend(chunk)
            clean = VT.sub(b'', self.raw[offset:])
            if pattern.search(clean):
                return clean
        raise Failure(reason)


def exchange(role, output, writer, wait):
    with sp.Popen([*SELF, role], stdin=sp.PIPE, stdout=sp.PIPE, text=True) as client:
        try:
            print(VT.sub(b'', output.raw).hex(), file=client.stdin, flush=True)
            keys = bytes.fromhex(client.stdout.readline())
            require(keys, role + '_replay')
            require(os.write(writer, keys) == len(keys), 'short_write')
            pattern = DRAFT if role == 'first' else REPLY
            update = output.until(pattern, wait, role + '_output')
            print(update.hex(), file=client.stdin, flush=True)
            require(client.wait(timeout=4) == 0, role + '_receipt')
        finally:
            if client.poll() is None:
                client.kill()


def unavailable(raw):
    # Redirected wsl.exe commonly emits UTF-16LE; ConPTY emits UTF-8. Do not
    # publish diagnostic text, distribution names, paths or terminal data.
    text = VT.sub(b'', raw.replace(b'\x00', b'')).lower()
    for reason, fragments in (
        ('no_distribution', (b'no installed distributions',)),
        ('default_distribution_missing', (b'wsl_e_default_distro_not_found', b'wsl_e_distro_not_found')),
        ('feature_disabled', (b'0x8007019e', b'wsl_e_wsl_optional_component_required',
                              b'optional component is not enabled')),
        ('not_installed', (b'subsystem for linux is not installed', b'wsl_e_wsl_not_installed')),
        ('update_required', (b'must be updated', b'requires an update to its kernel', b'0x800701bc')),
        ('virtualization_unavailable', (b'hcs_e_hyperv_not_installed', b'0x80370102',
                                        b'wsl2 is not supported with your current machine configuration')),
    ):
        if any(fragment in text for fragment in fragments):
            return reason
    return None


def wsl_command():
    exe = os.path.join(os.environ['SystemRoot'], 'System32', 'wsl.exe')
    if not os.path.isfile(exe):
        return 'executable_missing'
    guest = os.getenv('GENTRIX_TRIAL_WSL')
    if guest:
        require(os.getenv('RUNNER_ENVIRONMENT') == 'github-hosted' and
                re.fullmatch('GentrixTrial[0-9a-f]{32}', guest), 'unexpected_guest')
        return [exe, '--distribution', guest, '--cd', '/', '--exec', '/usr/bin/timeout',
                '30', '/bin/sh', '/usr/local/bin/gentrix-trial']
    try:
        listed = sp.run([exe, '--list', '--quiet'], stdin=sp.DEVNULL, capture_output=True,
                        creationflags=sp.CREATE_NO_WINDOW, timeout=12)
    except sp.TimeoutExpired as exc:
        # An install/update prompt can keep waiting even with stdin disconnected.
        reason = unavailable((exc.stdout or b'') + (exc.stderr or b''))
        if reason:
            return reason
        raise Failure('list_timeout') from exc
    reason = unavailable(listed.stdout + listed.stderr)
    if reason:
        return reason
    require(not listed.returncode, 'list_exit_' + str(listed.returncode))
    if not listed.stdout.removeprefix(b'\xff\xfe').replace(b'\x00', b'').strip():
        return 'no_distribution'
    # No install, shell profile, login, or change to the default distro. Bound
    # the Linux command independently of the Windows process/job lifetime.
    return [exe, '--exec', *SHELL]


SHELL = ['/bin/sh', '-c', 'command -v timeout >/dev/null || exit 120; exec timeout 30 /bin/sh -c "$1"',
         'probe', SH_JOB]


def trial(kind):
    if os.name == 'nt':
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from win32 import contain_worker, terminal
        contain_worker()
    else:
        terminal = posix_terminal
    if kind == 'wsl':
        argv = wsl_command()
        if isinstance(argv, str):
            return {'status': 'unavailable', 'reason': argv}
    elif kind == 'shell_pty':
        argv = SHELL
    else:
        argv = [*PYTHON, '-c', PY_JOB]

    with terminal(argv, *INITIAL) as (reader, writer, wait, resize):
        output = Output(reader)
        try:
            output.until(READY, wait, 'terminal_start', 25 if kind == 'wsl' else 6)
        except Failure:
            code = wait(0)
            if kind == 'wsl':
                reason = {120: 'timeout_missing', 121: 'stty_missing'}.get(code) or unavailable(output.raw)
                if reason:
                    return {'status': 'unavailable', 'reason': reason}
            if code is not None:
                raise Failure('terminal_start_exit_' + str(code))
            raise
        exchange('first', output, writer, wait)
        require(wait(0) is None, 'exited_while_parked')
        resize(*RESIZED)
        exchange('replacement', output, writer, wait)
        require(os.write(writer, b'close\r') == 6, 'close_write')
        require(wait(5000) == 0, 'terminal_exit')
    output.reader.join(4)
    require(not output.reader.is_alive(), 'drain_timeout')
    while (chunk := output.queue.get_nowait()) is not None:
        if isinstance(chunk, OSError):
            raise chunk
    return {'status': 'passed', 'frontends': 2, 'same_process': True, 'draft_recovered': True,
            'sizes': [INITIAL, RESIZED], 'fresh_reply': True, 'clean_close': True}


def supervise(kind):
    # A separate watchdog bounds even a blocked synchronous Win32 close/write.
    with sp.Popen([*SELF, 'worker', kind], stdin=sp.DEVNULL, stdout=sp.PIPE,
                  stderr=sp.DEVNULL, start_new_session=os.name == 'posix') as worker:
        try:
            worker.wait(timeout=60 if kind == 'wsl' else 25)
        except sp.TimeoutExpired:
            if os.name == 'posix':
                os.killpg(worker.pid, signal.SIGKILL)
            else:
                worker.kill()
            return {'status': 'failed', 'reason': 'watchdog'}
        if worker.returncode:
            return {'status': 'failed', 'reason': 'worker_exit_' + str(worker.returncode)}
        return json.load(worker.stdout)


if __name__ == '__main__':
    args = sys.argv[1:]
    if args in (['first'], ['replacement']):
        frontend(args[0])
    elif args[:1] == ['worker']:
        try:
            result = trial(args[1])
        except Failure as exc:
            result = {'status': 'failed', 'reason': str(exc)}
        except Exception as exc:
            result = {'status': 'failed', 'reason': type(exc).__name__, 'code': getattr(exc, 'winerror', None)}
        print(json.dumps(result))
    else:
        if os.name == 'nt' and not args:
            results = {kind: supervise(kind) for kind in ('conpty', 'wsl')}
        elif sys.platform == 'linux' and args == ['--preflight']:
            results = {kind: supervise(kind) for kind in ('python_pty', 'shell_pty')}
        else:
            results = {'conpty': {'status': 'failed', 'reason': 'requires_windows'}}
        print(json.dumps(results, separators=(',', ':')))
        sys.exit(int(any(row['status'] == 'failed' for row in results.values())))
