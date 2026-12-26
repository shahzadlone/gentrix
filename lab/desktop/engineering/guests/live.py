"""One private Electron sidecar per workspace; never point this at a login display.

With the matrix process() context and a fresh HOME on a private seat:
    with process(live.command(), log) as proc:
        guest = live.Live(proc)
        pair = guest.show(['gents', 'roam'], 560)
        pair = guest.key(0, 'a')       # enter on Roam advances the route
        pair = guest.resize(624)
        pair = guest.crash(0)
        guest.park()                   # paint neither image
        pair = guest.recover()

Each call returns current RGBA panes, also available as .pixels. .state holds
synthetic draft / route and clickable points in guest-local pixels. Use .click
with the actual native coordinates minus the pane origin, not a DOM click.
"""

import json
import os
from pathlib import Path
from select import select

from PIL import Image

HERE = Path(__file__).resolve().parent


def command():
    env = os.environ
    display = env['DISPLAY']
    if display != env['GENTRIX_PRIVATE_DISPLAY'] or display not in (':754', ':755', ':842', ':844'):
        raise ValueError('private seat required')
    # The private loopback is shared only with the child Pi test server. Keep
    # the X11 filesystem socket; abstract sockets do not cross net namespaces.
    socket = '/tmp/.X11-unix/X' + display[1:]
    home = Path(env['HOME']) / 'guests'
    home.mkdir(mode=0o700, exist_ok=True)
    args = ['bwrap', '--die-with-parent', '--unshare-net', '--unshare-pid',
            '--ro-bind', '/', '/', '--dev-bind', '/dev', '/dev', '--proc', '/proc',
            '--tmpfs', '/tmp', '--ro-bind', socket, socket, '--bind', str(home), str(home),
            '--chdir', str(home), '--clearenv', '--setenv', 'HOME', str(home)]
    for key in ('PATH', 'DISPLAY', 'XAUTHORITY', 'LANG', 'LD_LIBRARY_PATH',
                'GENTRIX_CHAT', 'GENTRIX_SDK', 'GUEST_RUNTIME', 'LIBGL_ALWAYS_SOFTWARE',
                'VK_DRIVER_FILES', 'LP_NUM_THREADS'):
        if key in env:
            args += ['--setenv', key, env[key]]
    return [*args, env['TRIAL_ELECTRON'], '--ozone-platform=x11', str(HERE / 'guest.cjs')]


class Live:
    def __init__(self, proc):
        self.proc = proc
        self.pixels = [b'', b'']
        self.state = [None, None]
        self.split = 560
        self.info = {}

    def _request(self, op, **args):
        self.proc.stdin.write((json.dumps(dict(op=op, **args)) + '\n').encode())
        self.proc.stdin.flush()
        # The first production Pi testServer builds its built-in plugins.
        timeout = 150 if 'roam' in args.get('names', ()) else 40
        if not select([self.proc.stdout], [], [], timeout)[0]:
            raise TimeoutError('guest control: ' + op)
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError('guest sidecar stopped: ' + op)
        reply = json.loads(line)
        self.info = reply['info']
        for i, state in enumerate(reply['state']):
            self.state[i] = state
            if not state:
                self.pixels[i] = b''
            elif i in reply['images']:
                width = self.split if i == 0 else 1120 - self.split
                raw = self.proc.stdout.read(width * 448 * 4)
                self.pixels[i] = Image.frombytes('RGBA', (width, 448), raw, 'raw', 'BGRA').tobytes()
        return self.pixels

    def show(self, names, split=560):
        self.split = split
        return self._request('show', names=names, split=split)

    def resize(self, split):
        self.split = split
        return self._request('resize', split=split)

    def key(self, side, key, lease=None):
        return self._request('key', side=side, key=key, lease=lease)

    def click(self, side, x, y, lease=None):
        return self._request('click', side=side, x=x, y=y, lease=lease)

    def park(self):
        return self._request('park')

    def recover(self):
        return self._request('recover')

    def crash(self, side):
        return self._request('crash', side=side)

    def revoke(self, side):
        return self._request('revoke', side=side)

    def grant(self, side):
        return self._request('grant', side=side)

    def reset(self):
        return self._request('reset')
