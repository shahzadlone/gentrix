"""Run a source-built Rio twice: Vulkan/lavapipe and the CPU rasterizer."""
import base64
import ctypes as c
import json
import os
from pathlib import Path
import re
import select
import subprocess as sp
import sys
import time
import tty

from cut import workload


def scene():
    tty.setraw(0)
    os.write(1, workload())
    os.write(1, b'\x1b[?25l\x1b[?1000h\x1b[?1006h\x1b[2J\x1b[H'
                b'\x1b[48;2;255;0;255m' + b' ' * 24 + b'\x1b[0m\r\n')
    os.write(1, '\x1b[38;2;255;255;255mREDRAW  e\u0301  界\x1b[0m'.encode())
    before = os.get_terminal_size()
    Path('ready').touch()
    received = bytearray()
    deadline = time.monotonic() + 18
    while time.monotonic() < deadline:
        if select.select([0], [], [], 0.02)[0]:
            received.extend(os.read(0, 1024))
        if Path('next').exists() and os.get_terminal_size() != before:
            break
    now = os.get_terminal_size()
    sixel = b'\x1b[9;3H\x1bPq#1;2;0;100;0#1!30~-!30~-!30~-!30~\x1b\\'
    alt = b'\x1b[?1049h\x1b[2J\x1b[H\x1b[48;2;0;255;255m' + b' ' * 24 + b'\x1b[0m'
    kitty = (b'\x1b[4;3H\x1b_Ga=T,f=24,t=d,s=20,v=20,i=31,c=6,r=3,q=2;'
             + base64.b64encode(b'\xff\0\0' * 400) + b'\x1b\\')
    for name, body in [('solo', sixel), ('alt', kitty + sixel), ('reverse', sixel + kitty)]:
        os.write(1, alt + body)
        while not Path('read-' + name).exists():
            time.sleep(0.02)
        os.write(1, b'\x1b[?1049l')
        while not Path('reset-' + name).exists():
            time.sleep(0.02)
    click = re.search(rb'\x1b\[<0;(\d+);(\d+)M', received)
    Path('state').write_text(json.dumps(dict(before=list(before), after=list(now),
        click=[int(click[1]), int(click[2])] if click else None,
        release=bool(re.search(rb'\x1b\[<0;\d+;\d+m', received)))))
    while not Path('stop').exists():
        time.sleep(0.02)


def exercise(cpu):
    name = 'cpu' if cpu else 'vulkan'
    home = Path('/home/lab') / name
    config = home / '.config/rio'
    config.mkdir(parents=True)
    home.chmod(0o700)
    (config / 'config.toml').write_text('[window]\nwidth = 800\nheight = 510\n'
        '[renderer]\nbackend = "Vulkan"\nuse-cpu = ' + str(cpu).lower() + '\n')
    os.chdir(home)
    env = dict(os.environ, DISPLAY=':813', HOME=str(home), XDG_RUNTIME_DIR=str(home),
        LP_NUM_THREADS='2', VK_DRIVER_FILES='/opt/share/vulkan/icd.d/lvp_icd.json')
    x = c.CDLL('/tools/frame.so')
    xvfb = sp.Popen(['Xvfb', ':813', '-screen', '0', '1280x880x24', '-nolisten', 'tcp', '-displayfd', '1'],
                    stdout=sp.PIPE, env=env)
    try:
        assert xvfb.stdout.readline().strip() == b'813'
        rio = sp.Popen(['rio', '--title', 'Study', '-w', str(home), '-e', '/usr/bin/python3',
                        '/study/render.py', 'scene'], stdout=sys.stderr, env=env)
        def until(test):
            deadline = time.monotonic() + 10
            while not test():
                if time.monotonic() >= deadline or rio.poll() is not None:
                    raise RuntimeError(f'{name}: no {test.__name__} (exit {rio.poll()})')
                time.sleep(0.04)

        def frame(index):
            def painted():
                nonlocal values
                values = (c.c_int * 7)()
                x.sample(values)
                return values[index] > 500 and values[5-index] == 0
            values = None
            until(painted)
            # Allow queued images and the next present to land after the color barrier.
            time.sleep(0.25)
            assert painted()
            return dict(zip(['width', 'height', 'magenta', 'cyan', 'red', 'green', 'white'], values))

        try:
            until(Path('ready').exists)
            until(x.locate)
            start = frame(2)
            x.press()
            time.sleep(0.12)
            x.reshape(624, 398)
            Path('next').touch()
            frames = {}
            for name in ['solo', 'alt', 'reverse']:
                frames[name] = frame(3)
                Path('read-' + name).touch()
                frames['restore'] = frame(2)
                Path('reset-' + name).touch()
            until(Path('state').exists)
            x.finish()
            Path('stop').touch()
            assert rio.wait(timeout=5) == 0
            return dict(**json.loads(Path('state').read_text()), start=start, **frames)
        finally:
            if rio.poll() is None:
                rio.terminate()
                rio.wait(timeout=5)
    finally:
        xvfb.terminate()
        xvfb.wait(timeout=5)


if __name__ == '__main__':
    if sys.argv[1:] == ['scene']:
        scene()
    else:
        print(json.dumps({'vulkan': exercise(False), 'cpu': exercise(True)}))
